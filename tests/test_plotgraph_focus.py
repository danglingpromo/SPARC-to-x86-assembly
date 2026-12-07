"""The focus browser: a graph too large to draw at once.

plotly draws every point on every frame, so a 20k-routine graph is minutes of
layout and a page that cannot be panned. Above a threshold the page becomes a
browser instead: a search box, a list of routines, and one neighbourhood drawn
at a time.

These tests pin the two things that make that work: the threshold, and the
neighbourhood being bounded in both depth and fan-out.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from f77port import callgraph, plotgraph


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def chain(tmp_path: pathlib.Path, n: int) -> callgraph.CallGraph:
    """*n* routines, each calling the next three."""
    for i in range(n):
        calls = "".join(f"      CALL S{j}(1)\n"
                        for j in range(i + 1, min(i + 4, n)))
        write(tmp_path, f"s{i}.f",
              f"      SUBROUTINE S{i}(N)\n      INTEGER N\n{calls}      END\n")
    return callgraph.build([tmp_path], follow_makefile=False)


class TestThreshold:
    def test_a_small_graph_gets_the_whole_picture(self, tmp_path):
        g = chain(tmp_path, 5)
        assert len(g.nodes) <= plotgraph.FOCUS_THRESHOLD
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        text = html.read_text()
        assert "var fig = {" in text
        assert "routine name..." not in text

    def test_a_large_graph_gets_the_focus_browser(self, tmp_path):
        g = chain(tmp_path, plotgraph.FOCUS_THRESHOLD + 20)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        text = html.read_text()
        assert "routine name..." in text
        assert "neighbourhood" in text

    def test_the_threshold_is_the_boundary(self, tmp_path):
        """One node over the threshold must switch modes."""
        g = chain(tmp_path, plotgraph.FOCUS_THRESHOLD + 1)
        assert len(g.nodes) > plotgraph.FOCUS_THRESHOLD
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        assert "routine name..." in html.read_text()

    def test_the_page_stays_small(self, tmp_path):
        """A focus page must not ship 20k pre-built figures."""
        g = chain(tmp_path, 1200)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        # 1200 nodes and ~3600 edges is a few hundred KB, not megabytes.
        assert html.stat().st_size < 2_000_000


class TestNeighbourhood:
    def test_depth_is_bounded(self, tmp_path):
        g = chain(tmp_path, 200)
        start = next(k for k, n in g.nodes.items() if n.name == "S100")
        keys = plotgraph._neighbourhood(g, start, depth=1)
        # One hop: the callers and callees of S100 only.
        names = {g.nodes[k].name for k in keys}
        assert "S100" in names
        assert "S99" in names
        assert "S101" in names
        assert "S105" not in names

    def test_two_hops_reach_further(self, tmp_path):
        g = chain(tmp_path, 200)
        start = next(k for k, n in g.nodes.items() if n.name == "S100")
        one = plotgraph._neighbourhood(g, start, depth=1)
        two = plotgraph._neighbourhood(g, start, depth=2)
        assert len(two) > len(one)

    def test_fanout_is_capped(self, tmp_path):
        """A hub called by 500 routines must not pull in all 500."""
        for i in range(500):
            write(tmp_path, f"c{i}.f",
                  f"      SUBROUTINE C{i}\n      CALL HUB(1)\n      END\n")
        write(tmp_path, "hub.f", "      SUBROUTINE HUB\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        hub = next(k for k, n in g.nodes.items() if n.name == "HUB")
        keys = plotgraph._neighbourhood(g, hub, depth=1, fanout=10)
        assert len(keys) <= 11  # the hub plus at most 10 callers

    def test_an_unknown_key_gives_just_itself(self, tmp_path):
        g = chain(tmp_path, 5)
        assert plotgraph._neighbourhood(g, "nope") == {"nope"}

    def test_a_cycle_terminates(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      CALL A(1)\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        a = next(k for k, n in g.nodes.items() if n.name == "A")
        keys = plotgraph._neighbourhood(g, a, depth=5)
        assert len(keys) == 2


class TestSubgraph:
    def test_only_the_requested_nodes_are_kept(self, tmp_path):
        g = chain(tmp_path, 50)
        keys = set(list(g.nodes)[:5])
        sub = plotgraph._subgraph(g, keys)
        assert set(sub.nodes) == keys

    def test_edges_to_outside_nodes_are_dropped(self, tmp_path):
        g = chain(tmp_path, 50)
        keys = set(list(g.nodes)[:5])
        sub = plotgraph._subgraph(g, keys)
        for edge in sub.edges:
            assert edge.src in keys
            if edge.resolved:
                assert all(t in keys for t in edge.targets)

    def test_unresolved_edges_are_kept(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL DGTSV(1)\n"
                               "      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        sub = plotgraph._subgraph(g, set(g.nodes))
        assert any(not e.resolved for e in sub.edges)


class TestPayload:
    def test_every_node_is_in_the_payload(self, tmp_path):
        g = chain(tmp_path, 30)
        payload = plotgraph._focus_payload(g)
        assert len(payload["nodes"]) == len(g.nodes)

    def test_every_edge_is_in_the_payload(self, tmp_path):
        g = chain(tmp_path, 30)
        payload = plotgraph._focus_payload(g)
        assert len(payload["edges"]) == len(g.edges)

    def test_the_payload_is_json_serialisable(self, tmp_path):
        g = chain(tmp_path, 30)
        json.dumps(plotgraph._focus_payload(g))  # must not raise

    def test_the_payload_is_embedded_in_the_page(self, tmp_path):
        g = chain(tmp_path, plotgraph.FOCUS_THRESHOLD + 20)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        text = html.read_text()
        m = re.search(r"var DATA = (\{.*?\});\n", text, re.S)
        assert m is not None
        doc = json.loads(m.group(1))
        assert len(doc["nodes"]) == len(g.nodes)


class TestLayoutScales:
    def test_a_deep_chain_does_not_blow_the_stack(self, tmp_path):
        """The recursive layering raised RecursionError on a real tree."""
        g = chain(tmp_path, 1200)
        pos = plotgraph.layout(g)  # must not raise
        assert len(pos) == len(g.nodes)

    def test_a_wide_graph_lays_out(self, tmp_path):
        for i in range(300):
            write(tmp_path, f"c{i}.f",
                  f"      SUBROUTINE C{i}\n      CALL HUB(1)\n      END\n")
        write(tmp_path, "hub.f", "      SUBROUTINE HUB\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        pos = plotgraph.layout(g)
        assert len(pos) == len(g.nodes)

    def test_layers_are_deterministic(self, tmp_path):
        g = chain(tmp_path, 100)
        assert plotgraph._layers(g) == plotgraph._layers(g)

    def test_a_root_is_at_layer_zero(self, tmp_path):
        g = chain(tmp_path, 20)
        layers = plotgraph._layers(g)
        roots = g.roots()
        assert all(layers[r] == 0 for r in roots)


class TestCollapsiblePanel:
    """The panel covers the picture. Collapsing it is how the graph gets the
    whole window, and the selection must survive the round trip.
    """

    def _page(self, tmp_path):
        g = chain(tmp_path, plotgraph.FOCUS_THRESHOLD + 20)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        return html.read_text()

    def test_the_panel_has_a_toggle(self, tmp_path):
        assert 'id="toggle"' in self._page(tmp_path)

    def test_the_panel_has_a_collapsed_state(self, tmp_path):
        assert "#panel.collapsed" in self._page(tmp_path)

    def test_the_body_is_hidden_when_collapsed(self, tmp_path):
        assert "#panel.collapsed #body" in self._page(tmp_path)

    def test_the_toggle_flips_the_class(self, tmp_path):
        assert 'addClass(panel, "collapsed")' in self._page(tmp_path)
        assert 'removeClass(panel, "collapsed")' in self._page(tmp_path)

    def test_the_keyboard_shortcut_is_bound(self, tmp_path):
        assert 'ev.key === "c"' in self._page(tmp_path)

    def test_the_shortcut_ignores_typing_in_the_search_box(self, tmp_path):
        """Pressing 'c' while searching must type a c, not collapse."""
        assert "INPUT|TEXTAREA" in self._page(tmp_path)

    def test_the_selection_is_remembered(self, tmp_path):
        assert "current = n" in self._page(tmp_path)

    def test_the_collapsed_chip_names_the_routine(self, tmp_path):
        assert "title.innerHTML = n.n" in self._page(tmp_path)

    def test_a_resize_is_announced(self, tmp_path):
        """Plotly sizes to its container, so it must be told."""
        assert 'initEvent("resize"' in self._page(tmp_path)

    def test_the_script_avoids_modern_dom_apis(self, tmp_path):
        """An older browser throws on these and the whole script stops, which
        is why the button did nothing on the Red Hat 8 box."""
        page = self._page(tmp_path)
        # Strip // comments: the code explains what it avoids, by name.
        code = "\n".join(line.split("//")[0] for line in page.splitlines())
        for modern in ("classList", "new Event(", "=>", "addEventListener"):
            assert modern not in code, modern

    def test_the_header_bar_also_toggles(self, tmp_path):
        assert "bar.onclick" in self._page(tmp_path)

    def test_the_keycode_fallback_is_present(self, tmp_path):
        """ev.key does not exist in an old browser; keyCode does."""
        assert "ev.keyCode === 67" in self._page(tmp_path)

    def test_a_small_graph_has_no_panel(self, tmp_path):
        g = chain(tmp_path, 5)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        assert 'id="toggle"' not in html.read_text()


class TestPlotReadiness:
    """newPlot is asynchronous. Reacting before it resolves throws "cannot read
    properties of dimensions", which is what happened on the slower machine.
    """

    def _page(self, tmp_path):
        g = chain(tmp_path, plotgraph.FOCUS_THRESHOLD + 20)
        html = tmp_path / "g.html"
        plotgraph.write_html(g, html)
        return html.read_text()

    def test_the_newplot_promise_is_kept(self, tmp_path):
        assert "window.__plotReady = Plotly.newPlot" in self._page(tmp_path)

    def test_the_focus_script_waits_for_it(self, tmp_path):
        assert "window.__plotReady" in self._page(tmp_path)
        assert "ready.then(start, start)" in self._page(tmp_path)

    def test_a_click_before_ready_is_queued(self, tmp_path):
        assert "pending = key" in self._page(tmp_path)

    def test_the_queued_click_wins_over_the_default(self, tmp_path):
        assert "if (pending)" in self._page(tmp_path)

    def test_the_first_draw_is_not_immediate(self, tmp_path):
        """The old code called draw() at the end of the script, before the
        promise could resolve."""
        page = self._page(tmp_path)
        assert "if (busiest) { current = busiest; draw(busiest.k); }\n})();" \
            not in page
