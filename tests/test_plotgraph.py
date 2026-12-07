"""The plotly page and the Mermaid flowchart must be well-formed.

Neither can be rendered in a test, so what is checked is the structure: the
figure has the traces plotly needs, the layout is deterministic, and the HTML
is a complete document that references plotly exactly once.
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


@pytest.fixture
def graph(tmp_path):
    write(tmp_path, "main.f", """\
      PROGRAM MAIN
      CALL SPLINE(1.0, 2)
      END
""")
    write(tmp_path, "spline.f", """\
      SUBROUTINE SPLINE(X, N)
      REAL X
      INTEGER N
      CALL DGTSV(1, 2)
      END
""")
    return callgraph.build([tmp_path], follow_makefile=False)


class TestLayout:
    def test_every_node_has_a_position(self, graph):
        pos = plotgraph.layout(graph)
        assert set(pos) == set(graph.nodes)

    def test_layout_is_deterministic(self, graph):
        assert plotgraph.layout(graph) == plotgraph.layout(graph)

    def test_roots_are_on_the_top_row(self, graph):
        pos = plotgraph.layout(graph)
        main = next(k for k, n in graph.nodes.items() if n.name == "MAIN")
        spline = next(k for k, n in graph.nodes.items() if n.name == "SPLINE")
        assert pos[main][1] > pos[spline][1]

    def test_rows_are_centred(self, graph):
        pos = plotgraph.layout(graph)
        xs = [x for x, _ in pos.values()]
        assert abs(sum(xs)) < 1e-9

    def test_cycle_does_not_hang(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      END
""")
        write(tmp_path, "b.f", """\
      SUBROUTINE B
      CALL A(1)
      END
""")
        g = callgraph.build([tmp_path], follow_makefile=False)
        pos = plotgraph.layout(g)  # must terminate
        assert len(pos) == 2


class TestFigure:
    def test_figure_has_data_and_layout(self, graph):
        fig = plotgraph.figure(graph)
        assert "data" in fig and "layout" in fig
        assert fig["data"]

    def test_node_trace_has_one_point_per_node(self, graph):
        fig = plotgraph.figure(graph)
        node_trace = fig["data"][-1]
        assert len(node_trace["x"]) == len(graph.nodes)
        assert len(node_trace["text"]) == len(graph.nodes)

    def test_unresolved_call_gets_a_label(self, graph):
        fig = plotgraph.figure(graph)
        texts = []
        for trace in fig["data"]:
            if trace.get("mode") == "text":
                texts.extend(trace["text"])
        assert "DGTSV" in texts

    def test_title_reports_the_stats(self, graph):
        fig = plotgraph.figure(graph, "my graph")
        title = fig["layout"]["title"]["text"]
        assert "my graph" in title
        assert "routines" in title

    def test_empty_graph_raises(self, tmp_path):
        g = callgraph.build([tmp_path], follow_makefile=False)
        with pytest.raises(plotgraph.PlotError):
            plotgraph.figure(g)


class TestHtml:
    def test_writes_a_complete_document(self, graph, tmp_path):
        out = tmp_path / "g.html"
        plotgraph.write_html(graph, out)
        text = out.read_text()
        assert text.startswith("<!DOCTYPE html>")
        assert "</html>" in text
        assert "Plotly.newPlot" in text

    def test_references_plotly_once(self, graph, tmp_path):
        out = tmp_path / "g.html"
        plotgraph.write_html(graph, out)
        text = out.read_text()
        assert text.count("plotly-2.27.0.min.js") == 1

    def test_embedded_figure_is_valid_json(self, graph, tmp_path):
        out = tmp_path / "g.html"
        plotgraph.write_html(graph, out)
        text = out.read_text()
        m = re.search(r"var fig = (\{.*?\});\n", text, re.S)
        assert m is not None
        json.loads(m.group(1))  # must not raise

    def test_local_plotly_js_is_inlined(self, graph, tmp_path):
        js = tmp_path / "plotly.min.js"
        js.write_text("/* fake plotly */")
        out = tmp_path / "g.html"
        plotgraph.write_html(graph, out, plotly_js=js)
        text = out.read_text()
        assert "cdn.plot.ly" not in text
        assert "data:text/javascript;base64," in text

    def test_creates_parent_directories(self, graph, tmp_path):
        out = tmp_path / "deep" / "nested" / "g.html"
        plotgraph.write_html(graph, out)
        assert out.is_file()

    def test_title_is_escaped(self, graph, tmp_path):
        out = tmp_path / "g.html"
        plotgraph.write_html(graph, out, title="a <b> & c")
        text = out.read_text()
        assert "&lt;b&gt;" in text
        assert "&amp;" in text


class TestMermaid:
    def test_starts_with_a_flowchart(self, graph):
        text = plotgraph.mermaid(graph)
        assert text.startswith("flowchart TD")

    def test_every_node_is_declared(self, graph):
        text = plotgraph.mermaid(graph)
        for node in graph.nodes.values():
            assert node.name in text

    def test_resolved_edge_is_drawn(self, graph):
        text = plotgraph.mermaid(graph)
        assert "-->" in text

    def test_unresolved_call_is_drawn_dashed(self, graph):
        text = plotgraph.mermaid(graph)
        assert "-.->" in text
        assert "DGTSV" in text
        assert "not found" in text

    def test_ends_with_a_newline(self, graph):
        assert plotgraph.mermaid(graph).endswith("\n")

    def test_node_ids_are_sanitised(self, graph):
        text = plotgraph.mermaid(graph)
        # A file path contains '/' and '.', which Mermaid rejects in an id.
        for line in text.splitlines():
            if line.strip().startswith("n") and "[" in line:
                node_id = line.strip().split("[")[0]
                assert re.fullmatch(r"n\d+", node_id), line
