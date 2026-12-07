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


class TestYamlBranches:
    def test_emit_a_bare_scalar_document(self):
        assert yamlout.dump("hello") == "hello\n"

    def test_emit_a_bare_list_document(self):
        assert yamlout.dump([1, 2]) == "- 1\n- 2\n"

    def test_emit_a_bare_empty_list(self):
        assert yamlout.dump([]) == "[]\n"

    def test_emit_a_bare_empty_map(self):
        assert yamlout.dump({}) == "{}\n"

    def test_emit_a_list_of_empty_maps(self):
        assert yamlread.load(yamlout.dump([{}, []])) == [{}, []]

    def test_emit_a_map_containing_an_empty_list(self):
        assert yamlread.load(yamlout.dump({"k": []})) == {"k": []}

    def test_emit_a_map_containing_an_empty_map(self):
        assert yamlread.load(yamlout.dump({"k": {}})) == {"k": {}}

    def test_emit_a_list_containing_a_multiline_string(self):
        doc = {"k": ["a\nb\n"]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_containing_a_nested_list(self):
        doc = {"k": [[1], [2, 3]]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_containing_a_nested_map(self):
        doc = {"k": [{"a": 1}, {"b": 2}]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_map_containing_a_nested_list_of_maps(self):
        doc = {"k": {"j": [{"a": 1}]}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_deeply_nested_list(self):
        doc = {"k": [[[1]]]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_of_multiline_strings(self):
        doc = {"k": ["a\nb\n", "c\nd\n"]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_map_with_a_multiline_value_and_a_nested_sibling(self):
        doc = {"a": "x\ny\n", "b": {"c": 1}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_of_scalars_after_a_nested_item(self):
        doc = {"k": [{"a": 1}, "plain", 2]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_of_multiline_after_a_nested_item(self):
        doc = {"k": [{"a": 1}, "x\ny\n"]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_list_of_empty_after_a_nested_item(self):
        doc = {"k": [{"a": 1}, [], {}]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_map_with_a_multiline_after_a_nested_item(self):
        doc = {"k": {"a": {"b": 1}, "c": "x\ny\n"}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_map_with_an_empty_after_a_nested_item(self):
        doc = {"k": {"a": {"b": 1}, "c": [], "d": {}}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_emit_a_map_with_a_scalar_after_a_nested_item(self):
        doc = {"k": {"a": {"b": 1}, "c": 2}}
        assert yamlread.load(yamlout.dump(doc)) == doc


class TestYamlReadBranches:
    def test_sequence_item_that_is_a_block_scalar(self):
        assert yamlread.load("k:\n  - |\n    a\n    b\n") == {"k": ["a\nb\n"]}

    def test_sequence_item_that_is_a_folded_scalar(self):
        assert yamlread.load("k:\n  - >\n    a\n    b\n") == {"k": ["a b\n"]}

    def test_sequence_item_that_is_a_nested_sequence(self):
        assert yamlread.load("k:\n  - - 1\n    - 2\n") == {"k": [[1, 2]]}

    def test_sequence_item_that_is_a_nested_map(self):
        assert yamlread.load("k:\n  - a: 1\n    b: 2\n") == {"k": [{"a": 1, "b": 2}]}

    def test_sequence_item_with_a_blank_line_inside(self):
        assert yamlread.load("k:\n  - a: 1\n\n    b: 2\n") == {"k": [{"a": 1, "b": 2}]}

    def test_nested_block_after_a_blank_line(self):
        assert yamlread.load("k:\n\n  a: 1\n") == {"k": {"a": 1}}

    def test_key_with_a_blank_line_then_a_sibling(self):
        assert yamlread.load("a:\n\nb: 1\n") == {"a": None, "b": 1}

    def test_block_scalar_with_trailing_blank_lines(self):
        assert yamlread.load("k: |\n  a\n\n\n") == {"k": "a\n"}

    def test_block_scalar_with_a_blank_line_inside(self):
        assert yamlread.load("k: |\n  a\n\n  b\n") == {"k": "a\n\nb\n"}

    def test_sequence_of_sequences_with_a_blank_line(self):
        assert yamlread.load("k:\n  - - 1\n\n    - 2\n") == {"k": [[1, 2]]}

    def test_sequence_item_with_a_nested_block_after_it(self):
        assert yamlread.load("k:\n  -\n    a: 1\n") == {"k": [{"a": 1}]}

    def test_sequence_item_with_nothing_after_it(self):
        assert yamlread.load("k:\n  -\n") == {"k": [None]}

    def test_quoted_key_with_an_escape(self):
        assert yamlread.load('"a\\tb": 1\n') == {"a\tb": 1}

    def test_unknown_escape_is_kept(self):
        assert yamlread.load('k: "a\\qb"\n') == {"k": "aqb"}

    def test_trailing_backslash_at_end_of_a_quoted_scalar(self):
        assert yamlread.load('k: "a\\\\"\n') == {"k": "a\\"}

    def test_hex_escape_at_the_end(self):
        assert yamlread.load('k: "\\x41"\n') == {"k": "A"}

    def test_plain_scalar_that_is_a_number(self):
        assert yamlread.load("k: 42\n") == {"k": 42}

    def test_plain_scalar_that_is_a_float(self):
        assert yamlread.load("k: 1.5\n") == {"k": 1.5}

    def test_plain_scalar_that_is_a_string(self):
        assert yamlread.load("k: hello\n") == {"k": "hello"}

    def test_sequence_at_the_top_level(self):
        assert yamlread.load("- 1\n- 2\n") == [1, 2]

    def test_sequence_item_that_is_a_plain_scalar(self):
        assert yamlread.load("- hello\n") == ["hello"]

    def test_sequence_item_that_is_a_quoted_scalar(self):
        assert yamlread.load('- "a b"\n') == ["a b"]

    def test_sequence_item_that_is_a_single_quoted_scalar(self):
        assert yamlread.load("- 'a b'\n") == ["a b"]

    def test_sequence_item_that_is_empty(self):
        assert yamlread.load("- []\n- {}\n") == [[], {}]

    def test_mapping_inside_a_sequence_item_with_a_nested_block(self):
        doc = "k:\n  - a:\n      b: 1\n"
        assert yamlread.load(doc) == {"k": [{"a": {"b": 1}}]}

    def test_mapping_inside_a_sequence_item_with_a_block_scalar(self):
        doc = "k:\n  - a: |\n      x\n      y\n"
        assert yamlread.load(doc) == {"k": [{"a": "x\ny\n"}]}

    def test_mapping_inside_a_sequence_item_with_an_empty_value(self):
        doc = "k:\n  - a:\n  - b: 1\n"
        assert yamlread.load(doc) == {"k": [{"a": None}, {"b": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_scalar(self):
        doc = "k:\n  - a: 1\n    b: 2\n"
        assert yamlread.load(doc) == {"k": [{"a": 1, "b": 2}]}

    def test_mapping_inside_a_sequence_item_with_a_list(self):
        doc = "k:\n  - a:\n      - 1\n"
        assert yamlread.load(doc) == {"k": [{"a": [1]}]}

    def test_mapping_inside_a_sequence_item_with_an_empty_list(self):
        doc = "k:\n  - a: []\n"
        assert yamlread.load(doc) == {"k": [{"a": []}]}

    def test_mapping_inside_a_sequence_item_with_an_empty_map(self):
        doc = "k:\n  - a: {}\n"
        assert yamlread.load(doc) == {"k": [{"a": {}}]}

    def test_mapping_inside_a_sequence_item_with_a_quoted_key(self):
        doc = 'k:\n  - "a b": 1\n'
        assert yamlread.load(doc) == {"k": [{"a b": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_block_scalar_key(self):
        doc = "k:\n  - a: |\n      x\n"
        assert yamlread.load(doc) == {"k": [{"a": "x\n"}]}

    def test_mapping_inside_a_sequence_item_with_a_folded_key(self):
        doc = "k:\n  - a: >\n      x\n      y\n"
        assert yamlread.load(doc) == {"k": [{"a": "x y\n"}]}

    def test_mapping_inside_a_sequence_item_with_a_nested_sequence(self):
        doc = "k:\n  - a:\n      - - 1\n"
        assert yamlread.load(doc) == {"k": [{"a": [[1]]}]}

    def test_mapping_inside_a_sequence_item_with_a_nested_map(self):
        doc = "k:\n  - a:\n      b:\n        c: 1\n"
        assert yamlread.load(doc) == {"k": [{"a": {"b": {"c": 1}}}]}

    def test_mapping_inside_a_sequence_item_with_a_blank_line(self):
        doc = "k:\n  - a: 1\n\n    b: 2\n"
        assert yamlread.load(doc) == {"k": [{"a": 1, "b": 2}]}

    def test_mapping_inside_a_sequence_item_with_a_comment(self):
        doc = "k:\n  - a: 1\n    # comment\n    b: 2\n"
        assert yamlread.load(doc) == {"k": [{"a": 1, "b": 2}]}

    def test_mapping_inside_a_sequence_item_with_a_document_marker(self):
        doc = "k:\n  - a: 1\n---\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_trailing_blank(self):
        doc = "k:\n  - a: 1\n\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_trailing_comment(self):
        doc = "k:\n  - a: 1\n# comment\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_trailing_marker(self):
        doc = "k:\n  - a: 1\n...\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_trailing_blank_line(self):
        doc = "k:\n  - a: 1\n\n\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}

    def test_mapping_inside_a_sequence_item_with_a_trailing_blank_and_comment(self):
        doc = "k:\n  - a: 1\n\n# comment\n"
        assert yamlread.load(doc) == {"k": [{"a": 1}]}
