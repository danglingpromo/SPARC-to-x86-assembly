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

    Longest-path layering, computed with a topological sweep. A cycle (mutual
    recursion) would make the sweep non-terminating, so a node already on the
    current path keeps the layer it has -- the graph is drawn, not proven
    acyclic.
    """
    layer: dict[str, int] = {}
    visiting: set[str] = set()

    def visit(key: str) -> int:
        if key in layer:
            return layer[key]
        if key in visiting:
            # A cycle. Break it at the current depth rather than recursing.
            return 0
        visiting.add(key)
        callers = graph.nodes[key].callers
        depth = 0 if not callers else 1 + max(visit(c) for c in callers)
        visiting.discard(key)
        layer[key] = depth
        return depth

    for key in graph.nodes:
        visit(key)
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


def _html(fig: dict, title: str, plotly_src: str) -> str:
    """Wrap a plotly figure in a page that renders it on load."""
    payload = json.dumps(fig)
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
<script>
  var fig = {payload};
  Plotly.newPlot("plot", fig.data, fig.layout,
                 {{responsive: true, displaylogo: false}});
</script>
</body>
</html>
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
    fig = figure(graph, title)
    if plotly_js is not None:
        js = pathlib.Path(plotly_js).read_text(errors="replace")
        src = "data:text/javascript;base64," + _b64(js)
    else:
        src = plotly_cdn or PLOTLY_CDN
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_html(fig, title, src))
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
    """
    ids: dict[str, str] = {}
    for i, key in enumerate(graph.nodes):
        ids[key] = f"n{i}"

    lines = ["flowchart TD"]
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
