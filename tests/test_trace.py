"""The trace must rank the file that actually explains the input.

The ranking is a heuristic, so the tests assert the *ordering* it promises
rather than exact scores: a name match beats a number match, a number match
beats proximity, and proximity beats "this routine reads input". Those
orderings are the contract; the weights are free to change.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, trace


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def project(tmp_path):
    """main reads input, calls spline, which calls tridiag in a library."""
    write(tmp_path, "main.f", """\
      PROGRAM MAIN
      REAL X(100), TOL
      INTEGER N
      READ(5,*) N, TOL
      CALL SPLINE(X, N, TOL)
      END
""")
    write(tmp_path, "spline.f", """\
      SUBROUTINE SPLINE(X, N, TOL)
      REAL X(N), TOL
      INTEGER N
      CALL TRIDIAG(X, N, TOL)
      END
""")
    write(tmp_path, "lib/tridiag.f", """\
      SUBROUTINE TRIDIAG(A, N, TOL)
      REAL A(N), TOL
      INTEGER N
      IF (TOL .LT. 1.0E-8) TOL = 1.0E-8
      END
""")
    return tmp_path


class TestTokenReading:
    def test_names_are_extracted(self, tmp_path):
        p = write(tmp_path, "in.dat", "SPLINE\nTENSION = 5\n")
        tokens = trace.read_tokens(p)
        assert "SPLINE" in tokens["names"]
        assert "TENSION" in tokens["names"]

    def test_stopwords_are_dropped(self, tmp_path):
        p = write(tmp_path, "in.dat", "the and for\n")
        assert trace.read_tokens(p)["names"] == []

    def test_distinctive_numbers_are_kept(self, tmp_path):
        p = write(tmp_path, "in.dat", "TOL = 1.0e-8\n")
        assert "1e-08" in trace.read_tokens(p)["numbers"]

    def test_small_integers_are_dropped(self, tmp_path):
        """A loop bound is not a tolerance; keeping it matches everything."""
        p = write(tmp_path, "in.dat", "N = 5\nM = 42\n")
        assert trace.read_tokens(p)["numbers"] == []

    def test_large_integers_are_kept(self, tmp_path):
        p = write(tmp_path, "in.dat", "N = 5000\n")
        assert "5000" in trace.read_tokens(p)["numbers"]

    def test_binary_input_is_refused(self, tmp_path):
        p = tmp_path / "in.bin"
        p.write_bytes(b"\x00\x01\x02binary")
        with pytest.raises(trace.TraceError):
            trace.read_tokens(p)

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(trace.TraceError):
            trace.read_tokens(tmp_path / "nope")


class TestRanking:
    def test_named_routine_ranks_first(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates[0].node.name == "SPLINE"

    def test_name_match_beats_number_match(self, project):
        inp = write(project, "in.dat", "SPLINE\nTOL = 1.0e-8\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates[0].node.name == "SPLINE"

    def test_number_match_is_found(self, project):
        inp = write(project, "in.dat", "1.0e-8\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        names = [c.node.name for c in res.candidates]
        assert "TRIDIAG" in names

    def test_input_reader_ranks_high_with_bare_numbers(self, project):
        """With no names to match, the routine that parses the input leads."""
        inp = write(project, "in.dat", "100 1.0e-8\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates[0].node.name == "MAIN"

    def test_callee_of_a_match_is_pulled_in(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        names = [c.node.name for c in res.candidates]
        assert "TRIDIAG" in names

    def test_library_routine_is_ranked(self, project):
        inp = write(project, "in.dat", "TRIDIAG\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.candidates[0].node.name == "TRIDIAG"

    def test_evidence_is_recorded(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        top = res.candidates[0]
        assert top.evidence
        assert any(e.kind == "name" for e in top.evidence)

    def test_empty_input_gives_a_note(self, project):
        inp = write(project, "in.dat", "the and for\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        assert res.notes
        assert res.candidates == []

    def test_limit_is_respected(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp, limit=2)
        assert len(res.candidates) <= 2

    def test_files_are_distinct_and_ordered(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        res = trace.trace(g, inp)
        files = res.files(5)
        assert len(files) == len(set(files))
        assert files[0].name == "spline.f"


class TestRendering:
    def test_render_names_the_top_candidate(self, project):
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        text = trace.render(trace.trace(g, inp))
        assert "SPLINE" in text
        assert "files to look at" in text

    def test_render_says_so_when_nothing_matches(self, project):
        inp = write(project, "in.dat", "the and for\n")
        g = callgraph.build([project], follow_makefile=False)
        text = trace.render(trace.trace(g, inp))
        assert "no routine" in text
        assert "--also" in text

    def test_as_dict_is_serialisable(self, project):
        import json
        inp = write(project, "in.dat", "SPLINE\n")
        g = callgraph.build([project], follow_makefile=False)
        doc = trace.as_dict(trace.trace(g, inp))
        json.dumps(doc)  # must not raise
        assert doc["candidates"][0]["routine"] == "SPLINE"
        assert doc["files"]
