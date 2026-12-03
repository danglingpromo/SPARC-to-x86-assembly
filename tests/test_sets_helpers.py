"""Helpers in sets.py that the end-to-end path does not reach."""

from __future__ import annotations

import pathlib
from types import SimpleNamespace

import pytest

from f77port import sets


class TestVerdict:
    """_verdict turns a comparison report into PASS/FAIL plus readable reasons."""

    def _report(self, **kw):
        base = dict(
            empty=False,
            leaks=SimpleNamespace(leaks={}, clean=True),
            ratios=SimpleNamespace(ok=True, only_in_sparc=[], only_in_x86=[],
                                   worst_deviation=0.0, deviations={}),
            sparc_loop=object(), x86_loop=object(),
            loop_ratios=None, loop_trusted=False,
            # The verdict now asks about input validity, so the stand-in has to
            # carry those fields. Defaults are "both files are fine".
            empty_side="", swapped="", wrong_lang="", binary="", build_log="",
            no_fp=False, first_token="-",
        )
        base.update(kw)
        ns = SimpleNamespace(**base)
        # Bind the real properties instead of restating their formulas, so this
        # stand-in cannot drift from Report's definition of success.
        from f77port import compare
        ns.loop_verdict_fails = compare.Report.loop_verdict_fails.fget(ns)
        ns.ok = compare.Report.ok.fget(ns)
        return ns

    def test_clean_report_passes(self):
        verdict, notes, problems = sets._verdict(self._report())
        assert verdict == "PASS"
        assert problems == []
        assert notes == []

    def test_empty_is_a_problem_not_a_pass(self):
        verdict, _, problems = sets._verdict(self._report(empty=True))
        assert verdict == "FAIL"
        assert any("no floating-point operations" in p for p in problems)

    def test_leaks_named(self):
        leaks = SimpleNamespace(leaks={"fma": 3}, clean=False)
        verdict, _, problems = sets._verdict(self._report(leaks=leaks))
        assert verdict == "FAIL"
        assert any("fma x3" in p for p in problems)

    def test_only_in_sparc_is_a_note(self):
        ratios = SimpleNamespace(ok=False, only_in_sparc=["fabs"],
                                 only_in_x86=[], worst_deviation=0.0,
                                 deviations={})
        verdict, notes, _ = sets._verdict(self._report(ratios=ratios))
        assert verdict == "PASS"
        assert any("only on SPARC side" in n and "fabs" in n for n in notes)

    def test_only_in_x86_is_a_note(self):
        ratios = SimpleNamespace(ok=False, only_in_sparc=[],
                                 only_in_x86=["fsqrt"], worst_deviation=0.0,
                                 deviations={})
        verdict, notes, _ = sets._verdict(self._report(ratios=ratios))
        assert verdict == "PASS"
        assert any("only on x86 side" in n and "fsqrt" in n for n in notes)

    def test_large_deviation_is_a_note_not_a_failure(self):
        """A class-share gap is the optimiser's choice, not a defect.

        Measured on the target machine: loopdev=0.502 alongside a numeric match
        on all 18 probe cases. Failing on the ratio would have called a
        correct port broken.
        """
        ratios = SimpleNamespace(ok=False, only_in_sparc=[], only_in_x86=[],
                                 worst_deviation=0.4,
                                 deviations={"fadd": 0.4, "fcom": 0.1})
        verdict, notes, problems = sets._verdict(self._report(ratios=ratios))
        assert verdict == "PASS"
        assert problems == []
        assert any("class fadd share differs by 0.400" in n for n in notes)

    def test_small_deviation_is_not_reported(self):
        ratios = SimpleNamespace(ok=True, only_in_sparc=[], only_in_x86=[],
                                 worst_deviation=0.1, deviations={"fadd": 0.1})
        verdict, notes, probs = sets._verdict(self._report(ratios=ratios))
        assert verdict == "PASS"
        assert probs == []
        assert not any("share differs" in n for n in notes)

    def test_missing_sparc_loop_is_a_note(self):
        _, notes, _ = sets._verdict(self._report(sparc_loop=None))
        assert any("no loop body found in the SPARC" in n for n in notes)

    def test_missing_x86_loop_is_a_note(self):
        _, notes, _ = sets._verdict(self._report(x86_loop=None))
        assert any("no loop body found in the x86" in n for n in notes)


class TestCompileToAsm:
    def test_missing_compiler_raises(self, tmp_path):
        with pytest.raises(sets.SetError, match="compiler not found"):
            sets._compile_to_asm(tmp_path / "a.f", tmp_path / "a.s",
                                 "no-such-compiler-xyz", [], [])

    def test_compile_failure_raises(self, tmp_path):
        src = tmp_path / "bad.f"
        src.write_text("this is not Fortran")
        with pytest.raises(sets.SetError, match="failed"):
            sets._compile_to_asm(src, tmp_path / "out.s", "gfortran",
                                 ["-std=legacy"], [])

    def test_successful_compile_writes_a_listing(self, tmp_path):
        src = tmp_path / "ok.f"
        src.write_text("      SUBROUTINE S\n      RETURN\n      END\n")
        out = tmp_path / "ok.s"
        sets._compile_to_asm(src, out, "gfortran", ["-std=legacy",
                                                   "-fno-automatic"], [])
        assert out.is_file() and out.stat().st_size > 0


class TestAssemble:
    def test_missing_gcc_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda _: None)
        with pytest.raises(sets.SetError, match="gcc not found"):
            sets._assemble(tmp_path / "a.s", tmp_path / "a.o")

    def test_bad_asm_raises(self, tmp_path):
        asm = tmp_path / "bad.s"
        asm.write_text("this is not assembly\n")
        with pytest.raises(sets.SetError, match="assembling"):
            sets._assemble(asm, tmp_path / "bad.o")


class TestCountClasses:
    def test_counts_every_instruction(self):
        counts = sets._count_classes(
            "\tmovss\t(%rdi), %xmm0\n\tmulss\t%xmm1, %xmm0\n\tret\n", "x86")
        assert counts["move"] == 1
        assert counts["fmul"] == 1
        assert counts["branch"] >= 1

    def test_empty_text_gives_empty_counts(self):
        assert sets._count_classes("", "x86") == {}


class TestCandidateListings:
    """Only real SPARC listings count -- an x86 listing must not."""

    def _write(self, path: pathlib.Path, text: str):
        path.write_text(text)

    def test_x86_listing_is_not_a_candidate(self, tmp_path, fixtures_dir):
        self._write(tmp_path / "x.s",
                    (fixtures_dir / "sample.x86.s").read_text())
        found = sets._candidate_listings(tmp_path)
        assert found == []

    def test_sparc_listing_is_a_candidate(self, tmp_path, fixtures_dir):
        self._write(tmp_path / "y.s",
                    (fixtures_dir / "sample.sparc.s").read_text())
        found = sets._candidate_listings(tmp_path)
        assert [p.name for p in found] == ["y.s"]

    def test_build_log_is_not_a_candidate(self, tmp_path):
        self._write(tmp_path / "z.s",
                    "compiling x.f\nf77 -c x.f\nsparc_compiler_rc=0\n")
        assert sets._candidate_listings(tmp_path) == []

    def test_excluded_file_is_skipped(self, tmp_path, fixtures_dir):
        f = tmp_path / "y.s"
        self._write(f, (fixtures_dir / "sample.sparc.s").read_text())
        assert sets._candidate_listings(tmp_path, exclude=f) == []

    def test_other_extensions_ignored(self, tmp_path, fixtures_dir):
        self._write(tmp_path / "y.txt2",
                    (fixtures_dir / "sample.sparc.s").read_text())
        assert sets._candidate_listings(tmp_path) == []


class TestDialectOf:
    @pytest.mark.parametrize("text,expect", [
        ("\t add  %g1, %o2, %l3\n", "sparc"),
        ("\t mov  %rsp, %rbp\n", "x86"),
        ("\t movss  %xmm0, %xmm1\n", "x86"),
        ("\t nop\n", ""),
    ])
    def test_register_names_decide(self, text, expect):
        from f77port import asmparse
        lines = asmparse.parse(text, asmparse.SPARC)
        assert sets._dialect_of(lines) == expect