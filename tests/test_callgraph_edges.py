"""Branches of the call-graph feature that a happy path does not reach.

These are the defensive paths: a file that cannot be read, a graph document
with a missing field, a YAML line the reader does not understand. Each one
exists so the tool reports a problem instead of raising, and each is tested so
that stays true.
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


class TestYamlReaderEdges:
    def test_single_quoted_scalar(self):
        assert yamlread.load("k: 'a b'\n") == {"k": "a b"}

    def test_single_quote_escape(self):
        assert yamlread.load("k: 'it''s'\n") == {"k": "it's"}

    def test_hex_escape(self):
        assert yamlread.load('k: "a\\x41b"\n') == {"k": "aAb"}

    def test_nan_and_inf(self):
        doc = yamlread.load("a: .nan\nb: .inf\nc: -.inf\n")
        assert doc["a"] != doc["a"]  # NaN is not equal to itself
        assert doc["b"] == float("inf")
        assert doc["c"] == float("-inf")

    def test_folded_scalar(self):
        assert yamlread.load("k: >\n  a\n  b\n")["k"] == "a b\n"

    def test_folded_scalar_strip(self):
        assert yamlread.load("k: >-\n  a\n  b\n")["k"] == "a b"

    def test_sequence_item_with_no_value(self):
        assert yamlread.load("k:\n  -\n  - x\n") == {"k": [None, "x"]}

    def test_key_with_no_value(self):
        assert yamlread.load("k:\n") == {"k": None}

    def test_a_bare_scalar_document_is_read(self):
        """A document may be a scalar, not only a mapping or a sequence."""
        assert yamlread.load("  not a key\n") == "not a key"

    def test_a_line_that_is_neither_key_nor_item_raises(self):
        """Inside a block, a line with no colon and no dash is unreadable."""
        with pytest.raises(yamlread.YamlError):
            yamlread.load("a: 1\nnot a key\n")

    def test_quoted_key(self):
        assert yamlread.load('"a b": 1\n') == {"a b": 1}

    def test_blank_lines_are_skipped(self):
        assert yamlread.load("\n\nk: v\n\n") == {"k": "v"}


class TestYamlWriterEdges:
    def test_control_character_is_escaped(self):
        text = yamlout.dump({"k": "a\x01b"})
        assert "\\x01" in text
        assert yamlread.load(text)["k"] == "a\x01b"

    def test_tab_is_escaped(self):
        text = yamlout.dump({"k": "a\tb"})
        assert yamlread.load(text)["k"] == "a\tb"

    def test_carriage_return_is_escaped(self):
        text = yamlout.dump({"k": "a\rb"})
        assert yamlread.load(text)["k"] == "a\rb"

    def test_trailing_space_forces_quoting(self):
        text = yamlout.dump({"k": "a \nb"})
        assert yamlread.load(text)["k"] == "a \nb"

    def test_nan_and_inf_round_trip(self):
        text = yamlout.dump({"a": float("nan"), "b": float("inf"),
                             "c": float("-inf")})
        doc = yamlread.load(text)
        assert doc["a"] != doc["a"]
        assert doc["b"] == float("inf")
        assert doc["c"] == float("-inf")

    def test_non_string_key(self):
        assert yamlread.load(yamlout.dump({1: "a"})) == {"1": "a"}


class TestScannerEdges:
    def test_unreadable_file_is_reported(self, tmp_path, monkeypatch):
        """A read error must be a note, not a crash.

        The error is simulated rather than produced with ``chmod 000``: root
        ignores the permission bits, so a chmod-based test passes as a normal
        user and fails in a container that runs as root. Patching ``read_text``
        tests the same code path on every machine.
        """
        p = tmp_path / "a.f"
        p.write_text("      SUBROUTINE A\n      END\n")

        def boom(*a, **k):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(pathlib.Path, "read_text", boom)
        res = srcscan.scan_fortran(p)
        assert res.routines == []
        assert res.notes

    def test_fixed_form_short_line(self, tmp_path):
        p = write(tmp_path, "a.f", "      SUBROUTINE A\nX\n      END\n")
        assert [r.name for r in srcscan.scan_fortran(p).routines] == ["A"]

    def test_continuation_without_a_previous_statement(self, tmp_path):
        p = write(tmp_path, "a.f", "     &CONTINUED\n      SUBROUTINE A\n"
                                   "      END\n")
        assert [r.name for r in srcscan.scan_fortran(p).routines] == ["A"]

    def test_free_form_leading_ampersand(self, tmp_path):
        p = write(tmp_path, "a.f90", """\
subroutine a
  call b(1, &
       & 2)
end subroutine
""")
        assert srcscan.scan_fortran(p).routines[0].calls == ["b"]

    def test_c_function_with_pointer_return(self, tmp_path):
        p = write(tmp_path, "a.c", """\
char *dup_name(const char *s)
{
    return 0;
}
""")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["dup_name"]

    def test_c_nested_braces(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(int n)
{
    if (n) {
        b();
    }
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == ["b"]

    def test_c_escaped_quote_in_string(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    printf("a \\" b(1)");
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []


class TestGraphEdges:
    def test_duplicate_routine_merges_calls(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      END
""")
        write(tmp_path, "a.h", "void A(void);\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        a_nodes = [n for n in g.nodes.values() if n.name == "A"]
        assert len(a_nodes) == 1

    def test_unreadable_file_is_noted(self, tmp_path, monkeypatch):
        """Simulated, not chmod: root ignores permission bits."""
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.suffix == ".f":
                raise PermissionError(13, "Permission denied")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert any("cannot read" in n for n in g.notes)

    def test_unreadable_makefile_is_noted(self, tmp_path, monkeypatch):
        """Simulated, not chmod: root ignores permission bits."""
        write(tmp_path, "Makefile", "SRC = a.f\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.name == "Makefile":
                raise PermissionError(13, "Permission denied")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        g = callgraph.build([tmp_path])
        assert any("Makefile" in n for n in g.notes)

    def test_depth_of_unreachable_node(self, tmp_path):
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
        a = next(k for k, n in g.nodes.items() if n.name == "A")
        assert g.depth_of(a) >= 0

    def test_file_limit_is_respected(self, tmp_path):
        for i in range(10):
            write(tmp_path, f"f{i}.f", f"      SUBROUTINE S{i}\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False, limit=3)
        assert len(g.files) <= 3


class TestPlotEdges:
    def test_cycle_layout_terminates(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      CALL A(1)\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        pos = plotgraph.layout(g)
        assert len(pos) == 2

    def test_mermaid_cap_is_reported(self, tmp_path):
        for i in range(30):
            write(tmp_path, f"f{i}.f",
                  f"      SUBROUTINE S{i}\n      CALL S{(i + 1) % 30}(1)\n"
                  f"      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        text = plotgraph.mermaid(g, max_nodes=2)
        # A truncated diagram that does not say so reads as the whole program.
        assert "showing 2 of 30 routines" in text
        assert "30 calls in the full graph" in text
        assert text.count("-->") == 1

    def test_mermaid_under_the_cap_has_no_notice(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        text = plotgraph.mermaid(g, max_nodes=200)
        assert "showing" not in text
        assert "A" in text and "B" in text

    def test_node_with_no_callers_is_sized_smallest(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        fig = plotgraph.figure(g)
        assert fig["data"][-1]["marker"]["size"] == [12]


class TestTraceEdges:
    def test_source_text_of_a_missing_file(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        node = next(iter(g.nodes.values()))
        node.file.unlink()
        assert trace._source_text(node) == ""

    def test_number_match_breaks_after_the_first(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      X = 1.0E-8
      Y = 2.0E-8
      END
""")
        inp = write(tmp_path, "in.dat", "1.0e-8\n2.0e-8\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        res = trace.trace(g, inp)
        top = res.candidates[0]
        assert sum(1 for e in top.evidence if e.kind == "number") == 1

    def test_trace_with_no_readers(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        inp = write(tmp_path, "in.dat", "A\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates[0].node.name == "A"

    def test_render_with_more_candidates_than_shown(self, tmp_path):
        for i in range(5):
            write(tmp_path, f"f{i}.f", f"      SUBROUTINE S{i}\n      END\n")
        inp = write(tmp_path, "in.dat", "S0\nS1\nS2\nS3\nS4\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        text = trace.render(trace.trace(g, inp), show=2)
        assert "S0" in text
