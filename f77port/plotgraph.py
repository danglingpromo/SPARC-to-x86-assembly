"""Draw the call graph as a self-contained plotly HTML page.

plotly is not a dependency and cannot become one: the tool installs with no
third-party packages so it runs on a locked-down target. So the page is written
by hand -- a JSON payload plus a small amount of JavaScript that calls
``Plotly.newPlot``. The library itself comes from a CDN by default, and can be
inlined with ``--plotly-js`` for a machine with no network.

The layout is computed here, in Python, rather than left to plotly. plotly has
no graph layout, and a force-directed layout would put a routine somewhere
different on every run, which makes two reports impossible to compare. A
layered layout is deterministic: depth from the roots decides the row, and the
order within a row is chosen to reduce crossings. The same graph always draws
the same picture.

Colour carries language (Fortran vs C), size carries fan-in (how many callers),
and a dashed edge means the callee was never found -- the case that matters,
because it is either a library or a tree the Makefile did not mention.
"""

from __future__ import annotations

import json
import pathlib

from . import callgraph

#: plotly.js from a CDN. Pinned: an unpinned URL means the page can change
#: under a reader who saved it.
PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.27.0.min.js"

#: Colours, one per language, plus the external/unresolved grey.
COLOURS = {
    "fortran": "#1f77b4",
    "c": "#ff7f0e",
    "external": "#9e9e9e",
}

#: Horizontal spacing between nodes in a row, and vertical spacing between rows.
X_GAP = 1.0
Y_GAP = 1.0


class PlotError(RuntimeError):
    """The graph could not be drawn."""


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def _layers(graph: callgraph.CallGraph) -> dict[str, int]:
    """Assign each node a row: 0 for a root, else 1 + the deepest caller.

    Longest-path layering, computed iteratively. The recursive form blew the
    interpreter's stack on a real tree: 20k routines with a deep call chain is
    a RecursionError, and the page then failed to generate at all.

    A cycle (mutual recursion) would make the sweep non-terminating, so a node
    already on the current path keeps the layer it has -- the graph is drawn,
    not proven acyclic.
    """
    layer: dict[str, int] = {}
    #: Nodes whose callers are all resolved, so their layer is final.
    done: set[str] = set()

    for start in graph.nodes:
        if start in done:
            continue
        # Explicit stack of (node, callers still to visit).
        stack: list[tuple[str, list[str]]] = [(start, list(graph.nodes[start].callers))]
        on_path: set[str] = {start}
        while stack:
            key, pending = stack[-1]
            if key in done:
                stack.pop()
                on_path.discard(key)
                continue
            # Drop callers already resolved; a caller on the current path is a
            # cycle and contributes 0 rather than recursing.
            remaining = [c for c in pending if c not in done and c not in on_path]
            if remaining:
                pending.remove(remaining[0])
                nxt = remaining[0]
                stack.append((nxt, list(graph.nodes[nxt].callers)))
                on_path.add(nxt)
                continue
            callers = graph.nodes[key].callers
            depth = 0
            for c in callers:
                if c in layer:
                    depth = max(depth, layer[c] + 1)
                # A caller not in layer is on the current path: a cycle, and
                # it contributes nothing.
            layer[key] = depth
            done.add(key)
            on_path.discard(key)
            stack.pop()
    return layer


def _order_rows(graph: callgraph.CallGraph,
                layer: dict[str, int]) -> dict[int, list[str]]:
    """Group nodes by row and order each row to reduce edge crossings.

    One barycenter pass: a node sits at the average position of its callers in
    the row above. That is the standard cheap heuristic and it is enough for
    graphs of this size; iterating to convergence would cost more than it buys.
    """
    rows: dict[int, list[str]] = {}
    for key, depth in layer.items():
        rows.setdefault(depth, []).append(key)

    for depth in sorted(rows):
        row = rows[depth]
        if depth == 0:
            row.sort(key=lambda k: graph.nodes[k].name.lower())
            continue
        above = rows.get(depth - 1, [])
        pos = {k: i for i, k in enumerate(above)}

        def barycenter(k: str) -> float:
            callers = [c for c in graph.nodes[k].callers if c in pos]
            if not callers:
                return float(len(above))
            return sum(pos[c] for c in callers) / len(callers)

        row.sort(key=lambda k: (barycenter(k), graph.nodes[k].name.lower()))
    return rows


def layout(graph: callgraph.CallGraph) -> dict[str, tuple[float, float]]:
    """Return ``key -> (x, y)`` for every node, deterministic for a given graph."""
    layer = _layers(graph)
    rows = _order_rows(graph, layer)
    pos: dict[str, tuple[float, float]] = {}
    for depth, row in rows.items():
        # Centre each row on x=0 so the picture is symmetric.
        width = (len(row) - 1) * X_GAP
        for i, key in enumerate(row):
            pos[key] = (i * X_GAP - width / 2.0, -depth * Y_GAP)
    return pos


# ---------------------------------------------------------------------------
# Traces
# ---------------------------------------------------------------------------


def _node_trace(graph: callgraph.CallGraph,
                pos: dict[str, tuple[float, float]]) -> dict:
    xs, ys, texts, hovers, colours, sizes = [], [], [], [], [], []
    for key, (x, y) in pos.items():
        node = graph.nodes[key]
        xs.append(x)
        ys.append(y)
        texts.append(node.name)
        fan_in = len(node.callers)
        hovers.append(
            f"<b>{node.name}</b><br>"
            f"language: {node.lang}<br>"
            f"file: {node.file.name}:{node.line}<br>"
            f"repo: {node.repo}<br>"
            f"callers: {fan_in}<br>"
            f"calls: {len(node.calls)}"
        )
        colours.append(COLOURS.get(node.lang, COLOURS["external"]))
        # Size grows with fan-in but saturates, so a hub does not dwarf the
        # rest of the picture.
        sizes.append(12 + min(fan_in, 8) * 3)
    return {
        "type": "scatter",
        "mode": "markers+text",
        "x": xs, "y": ys,
        "text": texts,
        "textposition": "bottom center",
        "hovertext": hovers,
        "hoverinfo": "text",
        "marker": {"size": sizes, "color": colours,
                   "line": {"width": 1, "color": "#333"}},
        # The language colours are explained by the HTML legend, so this trace
        # would only add a redundant "routines" entry to plotly's own legend.
        "name": "routines",
        "showlegend": False,
    }


def _edge_traces(graph: callgraph.CallGraph,
                 pos: dict[str, tuple[float, float]]) -> list[dict]:
    """Three traces: resolved edges, unresolved stubs, and their labels.

    An unresolved call has no target node, so it is drawn as a short stub below
    the caller with the missing name written at its end. Without the label the
    stub says "something is missing" but not what, which is the one thing the
    reader needs.
    """
    solid_x, solid_y = [], []
    dashed_x, dashed_y = [], []
    label_x, label_y, label_text = [], [], []
    for edge in graph.edges:
        if edge.src not in pos:
            continue
        sx, sy = pos[edge.src]
        if edge.resolved:
            for t in edge.targets:
                if t not in pos:
                    continue
                tx, ty = pos[t]
                solid_x += [sx, tx, None]
                solid_y += [sy, ty, None]
        else:
            tip = sy - Y_GAP * 0.6
            dashed_x += [sx, sx, None]
            dashed_y += [sy, tip, None]
            label_x.append(sx)
            label_y.append(tip - 0.12)
            label_text.append(edge.dst_name)

    traces = []
    if solid_x:
        traces.append({
            "type": "scatter", "mode": "lines",
            "x": solid_x, "y": solid_y,
            "line": {"width": 1, "color": "#888"},
            "hoverinfo": "none", "name": "call",
        })
    if dashed_x:
        traces.append({
            "type": "scatter", "mode": "lines",
            "x": dashed_x, "y": dashed_y,
            "line": {"width": 1, "color": "#c62828", "dash": "dot"},
            "hoverinfo": "none", "name": "unresolved call",
        })
        traces.append({
            "type": "scatter", "mode": "text",
            "x": label_x, "y": label_y, "text": label_text,
            "textposition": "middle center",
            "textfont": {"size": 10, "color": "#c62828"},
            "hoverinfo": "none", "showlegend": False,
        })
    return traces


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------


#: Above this many nodes the page renders one neighbourhood at a time instead
#: of the whole graph. plotly draws every point on every frame, so 20k nodes is
#: minutes of layout and a page that cannot be panned. The threshold is where
#: the whole-graph view stops being usable, not where it stops working.
FOCUS_THRESHOLD = 400

#: How many hops from the focused routine to include. Two is enough to see a
#: routine, its callers and its callees without pulling in the whole tree.
FOCUS_DEPTH = 2

#: How many neighbours to draw per focused routine. A hub called by 500
#: routines would otherwise redraw the same problem one level down.
FOCUS_FANOUT = 40


def _neighbourhood(graph: callgraph.CallGraph, key: str,
                   depth: int = FOCUS_DEPTH,
                   fanout: int = FOCUS_FANOUT) -> set[str]:
    """The nodes within *depth* hops of *key*, capped at *fanout* per hop.

    Both directions are followed: a caller is as interesting as a callee when
    the question is "what could have produced this number".
    """
    seen = {key}
    frontier = [key]
    out = graph.outgoing()
    for _ in range(depth):
        nxt: list[str] = []
        for k in frontier:
            node = graph.nodes.get(k)
            if node is None:
                continue
            neighbours = list(node.callers) + out.get(k, [])
            for n in neighbours[:fanout]:
                if n in graph.nodes and n not in seen:
                    seen.add(n)
                    nxt.append(n)
        frontier = nxt
        if not frontier:
            break
    return seen


def _subgraph(graph: callgraph.CallGraph, keys: set[str]) -> callgraph.CallGraph:
    """A graph holding only *keys* and the edges between them."""
    sub = callgraph.CallGraph()
    for k in keys:
        node = graph.nodes[k]
        sub.nodes[k] = node
        sub._by_name.setdefault(node.name.lower(), []).append(k)
    for edge in graph.edges:
        if edge.src in keys and (not edge.resolved
                                 or any(t in keys for t in edge.targets)):
            sub.edges.append(edge)
    sub.repos = graph.repos
    return sub


def _focus_payload(graph: callgraph.CallGraph) -> dict:
    """Per-routine figures, built lazily in the browser.

    Only the node list and the adjacency are shipped; the figure for a routine
    is computed when it is selected. Shipping 20k pre-built figures would be a
    larger file than the graph itself.
    """
    nodes = []
    for key, node in graph.nodes.items():
        nodes.append({
            "k": key,
            "n": node.name,
            "l": node.lang,
            "f": node.file.name,
            "ln": node.line,
            "r": node.repo,
            "c": len(node.callers),
        })
    edges = []
    for edge in graph.edges:
        if edge.resolved:
            for t in edge.targets:
                edges.append([edge.src, t, 1])
        else:
            edges.append([edge.src, edge.dst_name, 0])
    return {"nodes": nodes, "edges": edges}


def _html(fig: dict, title: str, plotly_src: str,
          focus: dict | None = None) -> str:
    """Wrap a plotly figure in a page that renders it on load.

    When *focus* is given the page is a browser instead of a single picture:
    a search box, a list of routines, and one neighbourhood drawn at a time.
    That is the only way a 20k-routine graph is usable -- plotly draws every
    point on every frame, so the whole graph at once is minutes of layout.
    """
    payload = json.dumps(fig)
    focus_js = ""
    # The panel markup is emitted only in focus mode. Emitting it always and
    # hiding it with CSS left a search box in the DOM of a small graph's page,
    # which is dead weight and makes the two modes indistinguishable to a
    # reader of the file.
    panel_html = ""
    if focus is not None:
        focus_js = _FOCUS_JS.replace("__DATA__", json.dumps(focus))
        panel_html = """\
<div id="panel">
  <div id="bar">
    <span id="title">routines</span>
    <button id="toggle" title="collapse the panel (c)">&#9664;</button>
  </div>
  <div id="body">
    <div id="hint">Type to find a routine, then click one to draw its
      neighbourhood.</div>
    <input id="q" placeholder="routine name...">
    <ul id="list"></ul>
  </div>
</div>"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_escape(title)}</title>
<script src="{_escape(plotly_src)}"></script>
<style>
  body {{ margin: 0; font-family: system-ui, sans-serif; background: #fff; }}
  #plot {{ width: 100vw; height: 100vh; }}
  .legend {{ position: fixed; top: 8px; left: 8px; font-size: 12px;
             background: rgba(255,255,255,.9); padding: 6px 10px;
             border: 1px solid #ddd; border-radius: 4px; }}
  .legend span {{ display: inline-block; margin-right: 12px; }}
  .swatch {{ display: inline-block; width: 10px; height: 10px;
             border-radius: 50%; margin-right: 4px; }}
  #panel {{ position: fixed; top: 8px; right: 8px; width: 320px;
            max-height: 90vh; overflow: auto; font-size: 12px;
            background: rgba(255,255,255,.96); padding: 8px 10px;
            border: 1px solid #ddd; border-radius: 4px; }}
  #panel.collapsed {{ width: auto; padding: 4px 6px; overflow: hidden; }}
  #panel.collapsed #body {{ display: none; }}
  #bar {{ display: flex; align-items: center; justify-content: space-between;
          gap: 8px; }}
  #title {{ font-weight: 600; color: #444; }}
  #toggle {{ border: 1px solid #ccc; background: #f7f7f7; cursor: pointer;
             border-radius: 3px; padding: 0 6px; font-size: 12px;
             line-height: 18px; }}
  #toggle:hover {{ background: #eee; }}
  #panel input {{ width: 100%; box-sizing: border-box; padding: 4px;
                  margin-bottom: 6px; }}
  #panel ul {{ list-style: none; margin: 0; padding: 0; }}
  #panel li {{ padding: 3px 4px; cursor: pointer; border-radius: 3px; }}
  #panel li:hover {{ background: #eef; }}
  #panel li.sel {{ background: #dde; font-weight: 600; }}
  #panel .meta {{ color: #666; }}
  #hint {{ color: #666; margin-bottom: 6px; }}
</style>
</head>
<body>
<div class="legend">
  <span><i class="swatch" style="background:{COLOURS['fortran']}"></i>Fortran</span>
  <span><i class="swatch" style="background:{COLOURS['c']}"></i>C</span>
  <span><i class="swatch" style="background:{COLOURS['external']}"></i>external</span>
  <span style="color:#c62828">&#8942; unresolved call</span>
</div>
<div id="plot"></div>
{panel_html}
<script>
  var fig = {payload};
  // newPlot is asynchronous. Calling Plotly.react before it resolves throws
  // "cannot read properties of dimensions" because the div has no _fullLayout
  // yet -- which is what happened on the slower machine. The focus script
  // waits for this promise instead of running on its own.
  window.__plotReady = Plotly.newPlot("plot", fig.data, fig.layout,
                 {{responsive: true, displaylogo: false}});
</script>
<script>
{focus_js}
</script>
</body>
</html>
"""


#: The focus browser. Kept as a template so the Python stays readable; the
#: only substitution is the data payload.
_FOCUS_JS = r"""
(function () {
  var DATA = __DATA__;
  var byKey = {};
  DATA.nodes.forEach(function (n) { byKey[n.k] = n; });
  var out = {}, inn = {};
  DATA.edges.forEach(function (e) {
    (out[e[0]] = out[e[0]] || []).push(e);
    if (e[2]) (inn[e[1]] = inn[e[1]] || []).push(e);
  });

  var DEPTH = 2, FANOUT = 40;
  var COLOURS = {fortran: "#1f77b4", c: "#ff7f0e", external: "#9e9e9e"};
  //: A draw requested before the first newPlot resolved.
  var pending = null;

  function neighbourhood(key) {
    var seen = {}; seen[key] = 1;
    var frontier = [key];
    for (var d = 0; d < DEPTH; d++) {
      var next = [];
      frontier.forEach(function (k) {
        var ns = [];
        (inn[k] || []).forEach(function (e) { ns.push(e[0]); });
        (out[k] || []).forEach(function (e) { if (e[2]) ns.push(e[1]); });
        ns.slice(0, FANOUT).forEach(function (n) {
          if (byKey[n] && !seen[n]) { seen[n] = 1; next.push(n); }
        });
      });
      frontier = next;
      if (!frontier.length) break;
    }
    return seen;
  }

  function draw(key) {
    var keys = neighbourhood(key);
    var list = Object.keys(keys);
    // Layered layout, computed here so the picture is deterministic.
    var layer = {}, depth = {};
    list.forEach(function (k) { depth[k] = 0; });
    for (var pass = 0; pass < 8; pass++) {
      var changed = false;
      list.forEach(function (k) {
        var callers = (inn[k] || []).map(function (e) { return e[0]; })
          .filter(function (c) { return keys[c]; });
        var d = 0;
        callers.forEach(function (c) { d = Math.max(d, (depth[c] || 0) + 1); });
        if (d !== depth[k]) { depth[k] = d; changed = true; }
      });
      if (!changed) break;
    }
    var rows = {};
    list.forEach(function (k) { (rows[depth[k]] = rows[depth[k]] || []).push(k); });
    var pos = {};
    Object.keys(rows).forEach(function (d) {
      var row = rows[d].sort();
      var w = (row.length - 1);
      row.forEach(function (k, i) { pos[k] = [i - w / 2, -d]; });
    });

    var xs = [], ys = [], text = [], hover = [], colour = [], size = [];
    list.forEach(function (k) {
      var n = byKey[k], p = pos[k];
      xs.push(p[0]); ys.push(p[1]); text.push(n.n);
      hover.push("<b>" + n.n + "</b><br>" + n.l + "<br>" + n.f + ":" + n.ln +
                 "<br>repo: " + n.r + "<br>callers: " + n.c);
      colour.push(COLOURS[n.l] || COLOURS.external);
      size.push(12 + Math.min(n.c, 8) * 3);
    });

    var sx = [], sy = [], dx = [], dy = [], lx = [], ly = [], lt = [];
    DATA.edges.forEach(function (e) {
      if (!keys[e[0]]) return;
      if (e[2]) {
        if (!keys[e[1]]) return;
        sx.push(pos[e[0]][0], pos[e[1]][0], null);
        sy.push(pos[e[0]][1], pos[e[1]][1], null);
      } else {
        var tip = pos[e[0]][1] - 0.6;
        dx.push(pos[e[0]][0], pos[e[0]][0], null);
        dy.push(pos[e[0]][1], tip, null);
        lx.push(pos[e[0]][0]); ly.push(tip - 0.12); lt.push(e[1]);
      }
    });

    var traces = [];
    if (sx.length) traces.push({type: "scatter", mode: "lines", x: sx, y: sy,
      line: {width: 1, color: "#888"}, hoverinfo: "none", name: "call"});
    if (dx.length) {
      traces.push({type: "scatter", mode: "lines", x: dx, y: dy,
        line: {width: 1, color: "#c62828", dash: "dot"},
        hoverinfo: "none", name: "unresolved call"});
      traces.push({type: "scatter", mode: "text", x: lx, y: ly, text: lt,
        textposition: "middle center",
        textfont: {size: 10, color: "#c62828"},
        hoverinfo: "none", showlegend: false});
    }
    traces.push({type: "scatter", mode: "markers+text", x: xs, y: ys,
      text: text, textposition: "bottom center", hovertext: hover,
      hoverinfo: "text", showlegend: false,
      marker: {size: size, color: colour,
               line: {width: 1, color: "#333"}}});

    // A click can arrive before the first newPlot resolves. Queue it rather
    // than throwing: react on an uninitialised div is the "dimensions" error.
    if (!window.__plotReady || !window.__plotReady.then) {
      pending = key;
      return;
    }
    Plotly.react("plot", traces, {
      title: {text: byKey[key].n + "  <sup>" + list.length + " routines within " +
                     DEPTH + " hops</sup>"},
      showlegend: true, hovermode: "closest",
      xaxis: {visible: false}, yaxis: {visible: false},
      margin: {l: 20, r: 20, t: 60, b: 20}, plot_bgcolor: "#fff"
    }, {responsive: true, displaylogo: false});
  }

  var panel = document.getElementById("panel");
  var q = document.getElementById("q");
  var ul = document.getElementById("list");
  var toggle = document.getElementById("toggle");
  var title = document.getElementById("title");
  var bar = document.getElementById("bar");
  panel.style.display = "block";

  // Collapsing the panel is how the picture gets the whole window. The
  // selection is kept, so expanding again shows the same routine rather than
  // resetting to the busiest one.
  //
  // Written against the oldest DOM the target machines run: no classList
  // second argument, no Event constructor, no arrow functions. An older
  // browser throws on any of those and the whole script stops, which is why
  // the button did nothing on the Red Hat 8 box while the rest of the page
  // still rendered.
  var current = null;

  function hasClass(el, name) {
    return (" " + el.className + " ").indexOf(" " + name + " ") >= 0;
  }
  function addClass(el, name) {
    if (!hasClass(el, name)) { el.className += " " + name; }
  }
  function removeClass(el, name) {
    el.className = (" " + el.className + " ")
      .replace(" " + name + " ", " ").replace(/^\s+|\s+$/g, "");
  }
  function fireResize() {
    // Plotly sizes to its container, so it must be told. createEvent is the
    // form every browser back to IE9 understands.
    var ev;
    try {
      ev = document.createEvent("Event");
      ev.initEvent("resize", true, true);
    } catch (e) {
      ev = document.createEvent("UIEvents");
      ev.initUIEvent("resize", true, true, window, 1);
    }
    window.dispatchEvent(ev);
  }

  function setCollapsed(on) {
    if (on) { addClass(panel, "collapsed"); } else { removeClass(panel, "collapsed"); }
    toggle.innerHTML = on ? "&#9654;" : "&#9664;";
    toggle.title = on ? "expand the panel (c)" : "collapse the panel (c)";
    title.innerHTML = (on && current) ? current.n : "routines";
    fireResize();
  }

  function flip() {
    setCollapsed(!hasClass(panel, "collapsed"));
  }

  // Both the button and the header bar toggle, so a click anywhere on the
  // strip works even if the button itself is hard to hit.
  toggle.onclick = function (ev) {
    if (ev && ev.stopPropagation) { ev.stopPropagation(); }
    flip();
    return false;
  };
  bar.onclick = function (ev) {
    if (ev && ev.target === toggle) { return; }
    flip();
  };

  document.onkeydown = function (ev) {
    ev = ev || window.event;
    var tag = (ev.target || ev.srcElement || {}).tagName || "";
    if ((ev.key === "c" || ev.keyCode === 67) &&
        !/^(INPUT|TEXTAREA)$/.test(tag)) {
      flip();
    }
  };

  function renderList(filter) {
    var f = (filter || "").toLowerCase();
    var hits = DATA.nodes.filter(function (n) {
      return !f || n.n.toLowerCase().indexOf(f) >= 0;
    }).sort(function (a, b) { return b.c - a.c || a.n.localeCompare(b.n); })
      .slice(0, 200);
    ul.innerHTML = "";
    hits.forEach(function (n) {
      var li = document.createElement("li");
      li.innerHTML = n.n + ' <span class="meta">' + n.f + ":" + n.ln + "</span>";
      li.onclick = function () {
        Array.prototype.forEach.call(ul.children,
          function (c) { removeClass(c, "sel"); });
        addClass(li, "sel");
        current = n;
        if (hasClass(panel, "collapsed")) { title.innerHTML = n.n; }
        draw(n.k);
      };
      ul.appendChild(li);
    });
  }

  q.oninput = function () { renderList(q.value); };
  q.onkeyup = function () { renderList(q.value); };
  renderList("");

  // Wait for the initial newPlot to finish before drawing over it. Plotly.react
  // on a div that has no layout yet throws "cannot read properties of
  // dimensions", and on a slow machine the promise has not resolved by the
  // time this script runs.
  function start() {
    // Start on the busiest routine so the page is not blank, unless a click
    // already asked for something else.
    if (pending) { var k = pending; pending = null; draw(k); return; }
    var busiest = DATA.nodes.slice()
      .sort(function (a, b) { return b.c - a.c; })[0];
    if (busiest) { current = busiest; draw(busiest.k); }
  }
  var ready = window.__plotReady;
  if (ready && typeof ready.then === "function") {
    ready.then(start, start);
  } else {
    start();
  }
})();
"""


def _escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def figure(graph: callgraph.CallGraph, title: str = "call graph") -> dict:
    """Build the plotly figure dict for *graph*."""
    if not graph.nodes:
        raise PlotError("the graph is empty; nothing to draw")
    pos = layout(graph)
    data = _edge_traces(graph, pos) + [_node_trace(graph, pos)]
    stats = graph.stats()
    return {
        "data": data,
        "layout": {
            "title": {
                "text": (f"{title}<br><sup>{stats['routines']} routines, "
                         f"{stats['edges']} calls, {stats['files']} files, "
                         f"{stats['repos']} repos</sup>"),
            },
            "showlegend": True,
            "hovermode": "closest",
            "xaxis": {"visible": False},
            "yaxis": {"visible": False},
            "margin": {"l": 20, "r": 20, "t": 60, "b": 20},
            "plot_bgcolor": "#fff",
        },
    }


def write_html(graph: callgraph.CallGraph, out: pathlib.Path,
               title: str = "call graph",
               plotly_js: pathlib.Path | None = None,
               plotly_cdn: str | None = None) -> pathlib.Path:
    """Write the page to *out* and return the path.

    *plotly_js* inlines a local copy of plotly.js instead of linking the CDN,
    which is what an air-gapped machine needs. The file is copied verbatim into
    a ``<script>`` block.

    *plotly_cdn* overrides the default CDN URL, for a machine that mirrors it
    internally. ``plotly_js`` wins when both are given.
    """
    # A graph too large to draw at once gets the focus browser instead. plotly
    # draws every point on every frame, so 20k nodes is minutes of layout and a
    # page that cannot be panned; one neighbourhood at a time is usable.
    focus = None
    if len(graph.nodes) > FOCUS_THRESHOLD:
        focus = _focus_payload(graph)
        fig = {"data": [], "layout": {}}
    else:
        fig = figure(graph, title)

    if plotly_js is not None:
        js = pathlib.Path(plotly_js).read_text(errors="replace")
        src = "data:text/javascript;base64," + _b64(js)
    else:
        src = plotly_cdn or PLOTLY_CDN
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_html(fig, title, src, focus=focus))
    return out


def _b64(text: str) -> str:
    import base64
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------------------
# Mermaid
# ---------------------------------------------------------------------------


def mermaid(graph: callgraph.CallGraph, *, max_nodes: int = 200) -> str:
    """A Mermaid flowchart of the graph, for pasting into a document or chat.

    Mermaid is the format an AI reads most reliably, and it renders in most
    markdown viewers. Node ids are sanitised because Mermaid rejects the
    characters a file path contains.

    *max_nodes* caps the drawing, not the graph. A flowchart of 3000 routines
    is unreadable and slow to render, so the default keeps it to a sample. The
    cap is reported in a comment at the top of the output: a silently
    truncated diagram reads as "this is the whole program", which is a lie the
    reader has no way to detect.
    """
    ids: dict[str, str] = {}
    for i, key in enumerate(graph.nodes):
        ids[key] = f"n{i}"

    total_nodes = len(ids)
    total_edges = len(graph.edges)
    lines = ["flowchart TD"]
    if total_nodes > max_nodes:
        lines.append(f"    %% showing {max_nodes} of {total_nodes} routines;"
                     f" {total_edges} calls in the full graph")
        lines.append(f"    %% raise the cap with --mermaid-max-nodes, or use"
                     f" --html for the whole graph")
        ids = dict(list(ids.items())[:max_nodes])
    for key, nid in ids.items():
        node = graph.nodes[key]
        label = node.name.replace('"', "'")
        if node.lang == "fortran":
            lines.append(f'    {nid}["{label}<br/><small>{node.file.name}'
                         f':{node.line}</small>"]')
        else:
            lines.append(f'    {nid}(["{label}<br/><small>{node.file.name}'
                         f':{node.line}</small>"])')

    drawn = 0
    for edge in graph.edges:
        if drawn >= max_nodes * 4:
            lines.append("    %% edge limit reached")
            break
        # An edge whose source is not a node cannot be drawn: the id lookup
        # would raise. That happens when a caller passes a hand-built graph.
        if edge.src not in ids:
            continue
        if edge.resolved:
            for t in edge.targets:
                if t not in ids:
                    continue
                lines.append(f"    {ids[edge.src]} --> {ids[t]}")
                drawn += 1
        else:
            # A missing callee gets its own node so the gap is visible.
            missing = "m_" + _sanitise(edge.dst_name)
            lines.append(f'    {missing}[/"{edge.dst_name} (not found)"/]')
            lines.append(f"    {ids[edge.src]} -.-> {missing}")
            drawn += 1
    return "\n".join(lines) + "\n"


def _sanitise(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name)
