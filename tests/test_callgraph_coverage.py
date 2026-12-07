"""Remaining branches of the call-graph feature.

These are the paths a normal project does not exercise: a symlink loop, a
library directory that does not exist, a graph document with a missing field.
Each exists so the tool degrades to a note instead of an exception, and each is
tested so that degradation stays true.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, plotgraph, srcscan, trace, yamlout, yamlread


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


class TestWalkSources:
    def test_symlink_loop_terminates(self, tmp_path):
        """A directory symlink pointing back up must not loop forever."""
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
        files = callgraph._walk_sources(tmp_path, limit=100)
        assert [f.name for f in files] == ["a.f"]

    def test_unreadable_directory_is_skipped(self, tmp_path, monkeypatch):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        real = pathlib.Path.iterdir

        def guarded(self):
            if self.name == "sub":
                raise PermissionError(13, "Permission denied")
            return real(self)

        (tmp_path / "sub").mkdir()
        monkeypatch.setattr(pathlib.Path, "iterdir", guarded)
        files = callgraph._walk_sources(tmp_path, limit=100)
        assert [f.name for f in files] == ["a.f"]

    def test_unresolvable_directory_is_skipped(self, tmp_path, monkeypatch):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        real = pathlib.Path.resolve

        def guarded(self, *a, **k):
            if self.name == "sub":
                raise OSError("broken link")
            return real(self, *a, **k)

        (tmp_path / "sub").mkdir()
        monkeypatch.setattr(pathlib.Path, "resolve", guarded)
        files = callgraph._walk_sources(tmp_path, limit=100)
        assert [f.name for f in files] == ["a.f"]

    def test_limit_stops_the_walk(self, tmp_path):
        for i in range(10):
            write(tmp_path, f"f{i}.f", f"      SUBROUTINE S{i}\n      END\n")
        assert len(callgraph._walk_sources(tmp_path, limit=3)) == 3


class TestBuildBranches:
    def test_missing_libdir_is_ignored(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = a.f\nLIBS = -L/nonexistent/dir -lfoo\nprog: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_relative_libdir_is_resolved(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = a.f\nLIBS = -Llib -lfoo\nprog: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {"A", "B"} <= {n.name for n in g.nodes.values()}

    def test_library_in_the_same_directory_is_not_a_second_repo(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = a.f\nprog: $(SRC) libx.a\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        (tmp_path / "libx.a").write_text("")
        g = callgraph.build([tmp_path])
        assert len(g.repos) == 1

    def test_extra_dir_that_does_not_exist_is_ignored(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False,
                            extra_dirs=[tmp_path / "nope"])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_makefile_with_no_sources_falls_back_to_a_walk(self, tmp_path):
        write(tmp_path, "Makefile", "FC = gfortran\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_plan_notes_are_copied_into_the_graph(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(shell find . -name '*.f')\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert any("unresolved" in n for n in g.notes)


class TestGraphQueries:
    def test_reachable_from_unknown_key(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert g.reachable_from(["nope"]) == set()

    def test_callers_of_unknown_key(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert g.callers_of("nope") == set()

    def test_depth_of_unknown_key(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert g.depth_of("nope") == -1

    def test_depth_of_empty_graph(self):
        g = callgraph.CallGraph()
        assert g.depth_of("nope") == -1

    def test_depth_through_a_chain(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      CALL C(1)\n      END\n")
        write(tmp_path, "c.f", "      SUBROUTINE C\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        c = next(k for k, n in g.nodes.items() if n.name == "C")
        assert g.depth_of(c) == 2

    def test_lookup_with_trailing_underscore(self, tmp_path):
        """A C caller reaching a Fortran routine: spline_ -> SPLINE."""
        write(tmp_path, "a.c", "int a(void)\n{\n    spline_(1);\n"
                               "    return 0;\n}\n")
        write(tmp_path, "b.f", "      SUBROUTINE SPLINE(N)\n"
                               "      INTEGER N\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        a = next(n for n in g.nodes.values() if n.name == "a")
        edge = next(e for e in g.edges if e.src == a.key)
        assert edge.resolved

    def test_stats_counts_external(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL DGTSV(1)\n"
                               "      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        stats = g.stats()
        assert stats["external"] == 0
        assert stats["resolved_edges"] == 0


class TestPlotBranches:
    def test_edge_from_unknown_node_is_skipped(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        g.edges.append(callgraph.Edge("nope", "also-nope"))
        fig = plotgraph.figure(g)
        assert fig["data"]

    def test_resolved_edge_to_unknown_target_is_skipped(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        edge = callgraph.Edge(next(iter(g.nodes)), "ghost")
        edge.resolved = True
        edge.targets = ["ghost"]
        g.edges.append(edge)
        fig = plotgraph.figure(g)
        assert fig["data"]

    def test_mermaid_skips_unknown_source(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        g.edges.append(callgraph.Edge("nope", "ghost"))
        text = plotgraph.mermaid(g)
        assert text.startswith("flowchart TD")


class TestTraceBranches:
    def test_source_cache_reads_each_file_once(self, tmp_path, monkeypatch):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      END
      SUBROUTINE B
      END
""")
        g = callgraph.build([tmp_path], follow_makefile=False)
        reads = []
        real = pathlib.Path.read_text

        def counting(self, *a, **k):
            reads.append(self)
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", counting)
        inp = write(tmp_path, "in.dat", "A\nB\n")
        trace.trace(g, inp)
        assert reads.count(tmp_path / "a.f") == 1

    def test_source_cache_handles_a_missing_file(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        node = next(iter(g.nodes.values()))
        node.file.unlink()
        cache = trace._SourceCache(g)
        assert cache.text_of(node) == ""

    def test_source_text_helper_without_a_cache(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        node = next(iter(g.nodes.values()))
        assert "SUBROUTINE A" in trace._source_text(node)

    def test_source_text_helper_on_a_missing_file(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        node = next(iter(g.nodes.values()))
        node.file.unlink()
        assert trace._source_text(node) == ""

    def test_number_that_is_not_a_number(self):
        assert trace._normalise_number("abc") == "abc"

    def test_distance_from_unknown_start(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert trace._distances_from(g, ["nope"]) == {}

    def test_candidate_with_no_evidence_is_not_ranked(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        inp = write(tmp_path, "in.dat", "ZZZ\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates == []

    def test_render_with_no_candidates(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        inp = write(tmp_path, "in.dat", "ZZZ\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        text = trace.render(trace.trace(g, inp))
        assert "no routine" in text

    def test_as_dict_with_no_candidates(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        inp = write(tmp_path, "in.dat", "ZZZ\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        doc = trace.as_dict(trace.trace(g, inp))
        assert doc["candidates"] == []
        assert doc["files"] == []


class TestYamlRoundTrip:
    """Every shape the emitter can produce must read back identically.

    One table, not fifty functions. Each row is a document shape, and the
    contract is the same for all of them: dump then load gives the original.
    A row that fails names the shape, which is more useful than a test name
    that describes a code path.
    """

    SHAPES = [
        ("bare scalar", "hello"),
        ("bare list", [1, 2]),
        ("bare empty list", []),
        ("bare empty map", {}),
        ("list of empty containers", [{}, []]),
        ("map with an empty list", {"k": []}),
        ("map with an empty map", {"k": {}}),
        ("list with a multiline string", {"k": ["a\nb\n"]}),
        ("list with a nested list", {"k": [[1], [2, 3]]}),
        ("list with a nested map", {"k": [{"a": 1}, {"b": 2}]}),
        ("map with a nested list of maps", {"k": {"j": [{"a": 1}]}}),
        ("deeply nested list", {"k": [[[1]]]}),
        ("list of multiline strings", {"k": ["a\nb\n", "c\nd\n"]}),
        ("multiline beside a nested sibling", {"a": "x\ny\n", "b": {"c": 1}}),
        ("scalars after a nested item", {"k": [{"a": 1}, "plain", 2]}),
        ("multiline after a nested item", {"k": [{"a": 1}, "x\ny\n"]}),
        ("empties after a nested item", {"k": [{"a": 1}, [], {}]}),
        ("multiline after a nested map", {"k": {"a": {"b": 1}, "c": "x\ny\n"}}),
        ("empties after a nested map", {"k": {"a": {"b": 1}, "c": [], "d": {}}}),
        ("scalar after a nested map", {"k": {"a": {"b": 1}, "c": 2}}),
    ]

    @pytest.mark.parametrize("label,doc", SHAPES, ids=[s[0] for s in SHAPES])
    def test_dump_then_load_is_identity(self, label, doc):
        assert yamlread.load(yamlout.dump(doc)) == doc

    @pytest.mark.parametrize("label,doc", SHAPES, ids=[s[0] for s in SHAPES])
    def test_dump_ends_with_one_newline(self, label, doc):
        text = yamlout.dump(doc)
        assert text.endswith("\n")
        assert not text.endswith("\n\n")


class TestYamlReadShapes:
    """The reader must handle every shape the emitter can write.

    A table, not one function per branch. Each row is a document and its
    expected value; a failure names the shape.
    """

    CASES = [
        ("block scalar item", "k:\n  - |\n    a\n    b\n", {"k": ["a\nb\n"]}),
        ("folded scalar item", "k:\n  - >\n    a\n    b\n", {"k": ["a b\n"]}),
        ("nested sequence item", "k:\n  - - 1\n    - 2\n", {"k": [[1, 2]]}),
        ("nested map item", "k:\n  - a: 1\n    b: 2\n",
         {"k": [{"a": 1, "b": 2}]}),
        ("blank line inside an item", "k:\n  - a: 1\n\n    b: 2\n",
         {"k": [{"a": 1, "b": 2}]}),
        ("nested block after a blank", "k:\n\n  a: 1\n", {"k": {"a": 1}}),
        ("key then a sibling", "a:\n\nb: 1\n", {"a": None, "b": 1}),
        ("block scalar trailing blanks", "k: |\n  a\n\n\n", {"k": "a\n"}),
        ("block scalar inner blank", "k: |\n  a\n\n  b\n", {"k": "a\n\nb\n"}),
        ("sequence of sequences", "k:\n  - - 1\n\n    - 2\n",
         {"k": [[1, 2]]}),
        ("item then a nested block", "k:\n  -\n    a: 1\n", {"k": [{"a": 1}]}),
        ("item with nothing after", "k:\n  -\n", {"k": [None]}),
        ("quoted key with an escape", '"a\\tb": 1\n', {"a\tb": 1}),
        ("unknown escape", 'k: "a\\qb"\n', {"k": "aqb"}),
        ("trailing backslash", 'k: "a\\\\"\n', {"k": "a\\"}),
        ("hex escape", 'k: "\\x41"\n', {"k": "A"}),
        ("plain number", "k: 42\n", {"k": 42}),
        ("plain float", "k: 1.5\n", {"k": 1.5}),
        ("plain string", "k: hello\n", {"k": "hello"}),
        ("top-level sequence", "- 1\n- 2\n", [1, 2]),
        ("plain scalar item", "- hello\n", ["hello"]),
        ("quoted scalar item", '- "a b"\n', ["a b"]),
        ("single-quoted item", "- 'a b'\n", ["a b"]),
        ("empty container items", "- []\n- {}\n", [[], {}]),
        ("map item with a nested block", "k:\n  - a:\n      b: 1\n",
         {"k": [{"a": {"b": 1}}]}),
        ("map item with a block scalar", "k:\n  - a: |\n      x\n      y\n",
         {"k": [{"a": "x\ny\n"}]}),
        ("map item with an empty value", "k:\n  - a:\n  - b: 1\n",
         {"k": [{"a": None}, {"b": 1}]}),
        ("map item with a list", "k:\n  - a:\n      - 1\n",
         {"k": [{"a": [1]}]}),
        ("map item with an empty list", "k:\n  - a: []\n", {"k": [{"a": []}]}),
        ("map item with an empty map", "k:\n  - a: {}\n", {"k": [{"a": {}}]}),
        ("map item with a quoted key", 'k:\n  - "a b": 1\n',
         {"k": [{"a b": 1}]}),
        ("map item with a folded value", "k:\n  - a: >\n      x\n      y\n",
         {"k": [{"a": "x y\n"}]}),
        ("map item with a nested sequence", "k:\n  - a:\n      - - 1\n",
         {"k": [{"a": [[1]]}]}),
        ("map item with a nested map", "k:\n  - a:\n      b:\n        c: 1\n",
         {"k": [{"a": {"b": {"c": 1}}}]}),
        ("map item with a comment", "k:\n  - a: 1\n    # c\n    b: 2\n",
         {"k": [{"a": 1, "b": 2}]}),
        ("map item then a marker", "k:\n  - a: 1\n---\n", {"k": [{"a": 1}]}),
        ("map item then a trailing blank", "k:\n  - a: 1\n\n",
         {"k": [{"a": 1}]}),
    ]

    @pytest.mark.parametrize("label,text,expected", CASES,
                             ids=[c[0] for c in CASES])
    def test_a_shape_reads_back(self, label, text, expected):
        assert yamlread.load(text) == expected


