"""sets.py: discovery, the analyze pipeline, and the two renderings."""

from __future__ import annotations

import pathlib
import shutil

import pytest

from f77port import sets

SUN = ["-g", "-O", "-KPIC", "-DSYSV"]
needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None
                               and shutil.which("gfortran") is None,
                               reason="needs a native toolchain")

SPARC_S = """\t.file\t"sample.f"
\t.text
\t.globl\tsample_
sample_:
\t!#PROLOGUE# 0
\tsave\t%sp, -128, %sp
\tld\t[%fp-20], %f2
\tfmuls\t%f2, %f4, %f6
\tfadds\t%f6, %f8, %f10
\tret
\trst
"""


def _files(d, name="s"):
    return sets.discover(d, name)


class TestDiscover:
    def test_not_a_directory(self, tmp_path):
        with pytest.raises(sets.SetError, match="not a directory"):
            sets.discover(tmp_path / "missing", "s")

    def test_no_matching_files_lists_what_it_looked_for(self, tmp_path):
        with pytest.raises(sets.SetError) as exc:
            sets.discover(tmp_path, "s")
        assert "looked for" in str(exc.value)
        assert "s.sparc.s" in str(exc.value)

    def test_relative_path_is_resolved(self, tmp_path, monkeypatch):
        (tmp_path / "s.sparc.s").write_text(SPARC_S)
        monkeypatch.chdir(tmp_path)
        found = sets.discover(pathlib.Path("."), "s")
        assert found.directory.is_absolute()

    def test_every_present_side_is_recorded(self, tmp_path):
        for suffix in (".sparc.s", ".sparc.f", ".x86.s", ".x86.f"):
            (tmp_path / f"s{suffix}").write_text("x")
        found = _files(tmp_path)
        assert found.sparc_asm and found.sparc_source
        assert found.x86_asm and found.x86_source


class TestCandidates:
    def test_empty_file_is_skipped(self, tmp_path):
        (tmp_path / "empty.s").write_text("   \n\n")
        assert sets._candidate_listings(tmp_path) == []

    def test_file_without_instructions_is_skipped(self, tmp_path):
        (tmp_path / "data.s").write_text(".section .rodata\n.long 1\n")
        assert sets._candidate_listings(tmp_path) == []

    def test_directory_entry_is_skipped(self, tmp_path):
        (tmp_path / "dir.s").mkdir()
        assert sets._candidate_listings(tmp_path) == []


class TestAnalyzeErrors:
    def test_missing_sparc_reference(self, tmp_path):
        (tmp_path / "s.x86.s").write_text("x")
        with pytest.raises(sets.SetError, match="missing s.sparc.s"):
            sets.analyze(tmp_path, "s")

    def test_missing_both_x86_forms(self, tmp_path):
        (tmp_path / "s.sparc.s").write_text(SPARC_S)
        with pytest.raises(sets.SetError, match="missing both"):
            sets.analyze(tmp_path, "s")


class TestAnalyzePipeline:
    def test_foreign_sparc_side_names_the_candidates(self, tmp_path,
                                                     fixtures_dir):
        """A build log under s.sparc.s must point at the real listings."""
        (tmp_path / "s.sparc.s").write_text("f77 -c s.f\nsparc_compiler_rc=0\n")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "real.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, write=False)
        assert res.verdict == "FAIL"
        blob = " ".join(res.problems)
        assert "not assembly" in blob
        assert "real.s" in blob
        assert res.candidate_listings == ["real.s"]

    def test_foreign_sparc_side_with_no_candidates_says_regenerate(self,
                                                                  tmp_path,
                                                                  fixtures_dir):
        (tmp_path / "s.sparc.s").write_text(
            "f77 -c s.f\nsparc_compiler_rc=0\n")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, write=False)
        assert any("regenerate" in p for p in res.problems)

    def test_passing_pair_writes_the_normalized_listing(self, tmp_path,
                                                        fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN)
        assert res.verdict == "PASS", res.problems
        assert res.new_asm is not None and res.new_asm.is_file()

    @needs_gcc
    def test_compile_object_produces_an_object(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, compile_object=True)
        assert res.verdict == "PASS", res.problems
        assert res.new_obj is not None and res.new_obj.is_file()

    def test_failing_pair_writes_nothing(self, tmp_path, fixtures_dir):
        """The verdict is decided before the write; a FAIL leaves no artifact."""
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "leaky.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN)
        assert res.verdict == "FAIL"
        assert res.new_asm is None
        assert not list(tmp_path.glob("s.new.*"))

    def test_dry_run_writes_nothing(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, write=False)
        assert res.new_asm is None
        assert not list(tmp_path.glob("s.new.*"))

    def test_x86_source_is_compiled_when_no_listing_exists(self, tmp_path,
                                                           fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        (tmp_path / "s.x86.f").write_text(
            "      SUBROUTINE S(A, B)\n"
            "      REAL A, B\n"
            "      B = A * 2.0\n"
            "      RETURN\n"
            "      END\n")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, write=False)
        assert res.generated_x86 is True
        assert any("generated s.x86.s" in n for n in res.notes)

    def test_diffs_record_class_deltas(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN, write=False)
        assert isinstance(res.diffs, dict)


class TestReceipt:
    def test_no_report(self, tmp_path):
        res = sets.AnalysisResult(files=sets.SetFiles("s", tmp_path, {}))
        assert "no comparison" in sets.receipt(res)

    def test_names_the_output_when_written(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        res = sets.analyze(tmp_path, "s", sun_flags=SUN)
        line = sets.receipt(res)
        assert "out=s.new.x86.s" in line


class TestRender:
    def _res(self, tmp_path):
        return sets.AnalysisResult(files=sets.SetFiles("s", tmp_path, {}))

    def test_pass_wording(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "s.x86.s")
        text = sets.render(sets.analyze(tmp_path, "s", sun_flags=SUN))
        assert "VERDICT: PASS" in text
        assert "-- output --" in text

    def test_fail_wording_tells_you_not_to_splice(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "s.sparc.s")
        shutil.copy(fixtures_dir / "leaky.x86.s", tmp_path / "s.x86.s")
        text = sets.render(sets.analyze(tmp_path, "s", sun_flags=SUN))
        assert "VERDICT: FAIL" in text
        assert "do not splice" in text
        assert "! " in text

    def test_render_of_a_bare_result_does_not_crash(self, tmp_path):
        assert "VERDICT" in sets.render(self._res(tmp_path))

class TestGuardMustNotBeSilentlySkipped:
    """A declined MXCSR guard has to be visible, and has to fail the run.

    Seen in practice: `improve` printed PASS, the object shipped without the
    guard, and `grep -c mxcsr` on the normalized assembly returned 0. The guard
    notes existed but nothing printed them, so a partially-normalized object
    looked verified.

    The guard matters because a caller with FTZ/DAZ set makes x86 flush a
    subnormal result to zero, where SPARC produces the subnormal. Measured:
    a/b = 1e-310 gives 000012688b70e62b with the guard and 0000000000000000
    without it -- a wrong answer, with no diagnostic.
    """

    C_NOFP = (
        "double f(double a, double b) { return a / b; }\n")

    def _no_frame_pointer_listing(self, tmp_path):
        """A listing with no %rbp prologue, which is what -O emits."""
        asm = tmp_path / "nofp.s"
        # The red zone is already in use, which is what made normalization
        # decline: it cannot put the guard there without clobbering the
        # compiler's own spill slot.
        asm.write_text(
            "\t.text\n"
            "\t.globl\tf_\n"
            "\tf_:\n"
            "\tmovsd\t-16(%rsp), %xmm0\n"
            "\tdivsd\t%xmm1, %xmm0\n"
            "\tmovsd\t%xmm0, -16(%rsp)\n"
            "\tret\n")
        return asm

    def test_guard_skipped_fails_the_verdict(self, tmp_path, fixtures_dir):
        import shutil
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        (d / "t.sparc.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        (d / "t.x86.s").write_text(self._no_frame_pointer_listing(d).read_text())
        res = sets.analyze(d, "t", sun_flags=["-g", "-O"], write=False)
        assert res.verdict == "FAIL"
        assert res.guard_missing
        assert any("-fno-omit-frame-pointer" in p for p in res.problems)

    def test_the_reason_names_the_flag(self, tmp_path, fixtures_dir):
        import shutil
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        (d / "t.sparc.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        (d / "t.x86.s").write_text(self._no_frame_pointer_listing(d).read_text())
        res = sets.analyze(d, "t", sun_flags=["-g", "-O"], write=False)
        blob = " ".join(res.problems)
        assert "MXCSR guard not inserted" in blob
        assert "fno-omit-frame-pointer" in blob

    def test_a_framed_listing_still_passes_and_gets_the_guard(
            self, tmp_path, fixtures_dir):
        import shutil
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", d / "t.x86.s")
        (d / "t.sparc.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        res = sets.analyze(d, "t", sun_flags=["-g", "-O"])
        assert res.verdict == "PASS", res.problems
        assert not res.guard_missing
        assert "mxcsr" in res.new_asm.read_text()


class TestPlainSourceIsTheX86Source:
    """A real project's Makefile compiles NAME.f, not NAME.x86.f.

    Requiring the set convention meant --rebuild-x86 had nothing to build from
    on a directory that was otherwise perfectly normal, and the flag silently
    did nothing. The explicit NAME.x86.f still wins when both exist.
    """

    def test_plain_f_is_found(self, tmp_path, fixtures_dir):
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        (d / "t.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        f = sets.discover(d, "t")
        assert f.x86_source is not None and f.x86_source.name == "t.f"

    def test_explicit_x86_f_still_wins(self, tmp_path, fixtures_dir):
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        (d / "t.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        (d / "t.x86.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        assert sets.discover(d, "t").x86_source.name == "t.x86.f"

    @needs_gcc
    def test_rebuild_x86_uses_the_plain_source(self, tmp_path, fixtures_dir):
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        (d / "t.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        res = sets.analyze(d, "t", sun_flags=["-g", "-O", "-KPIC", "-DSYSV"],
                           extra_flags=["-fno-omit-frame-pointer"],
                           rebuild_x86=True, write=False)
        assert res.generated_x86
        assert not res.guard_missing
        assert res.verdict == "PASS", res.problems


class TestDiscoverAll:
    """A real archive dir has many routines; the Makefile compiles all of them."""

    def test_finds_every_stem(self, tmp_path, fixtures_dir):
        for n in ("alpha", "beta"):
            (tmp_path / f"{n}.f").write_text(
                (fixtures_dir / "trouble_sub.f").read_text())
            shutil.copy(fixtures_dir / "sample.sparc.s",
                        tmp_path / f"{n}.sparc.s")
        names = sorted(f.name for f in sets.discover_all(tmp_path))
        assert names == ["alpha", "beta"]

    def test_numprobe_driver_is_not_a_stem(self, tmp_path, fixtures_dir):
        """NAME.numprobe.f is a generated probe, not a library source."""
        (tmp_path / "alpha.f").write_text(
            (fixtures_dir / "trouble_sub.f").read_text())
        shutil.copy(fixtures_dir / "sample.sparc.s",
                    tmp_path / "alpha.sparc.s")
        (tmp_path / "alpha.numprobe.f").write_text(
            (fixtures_dir / "trouble_sub.f").read_text())
        names = [f.name for f in sets.discover_all(tmp_path)]
        assert names == ["alpha"]

    def test_not_a_directory_is_an_error(self, tmp_path):
        with pytest.raises(sets.SetError, match="not a directory"):
            sets.discover_all(tmp_path / "nope")

    def test_empty_directory_is_an_error(self, tmp_path):
        with pytest.raises(sets.SetError, match="no Fortran sources"):
            sets.discover_all(tmp_path)

    def test_stem_with_no_set_is_skipped(self, tmp_path):
        """A lone NAME.f77 has no set convention match; skip, do not fail."""
        (tmp_path / "orphan.f77").write_text("      END\n")
        with pytest.raises(sets.SetError, match="no analysable sets"):
            sets.discover_all(tmp_path)


class TestRebuildWithoutSource:
    """--rebuild-x86 with no Fortran source has nothing to rebuild from."""

    def test_rebuild_with_only_asm_is_an_error(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "t.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", tmp_path / "t.x86.s")
        with pytest.raises(sets.SetError, match="no t.x86.f"):
            sets.analyze(tmp_path, "t", sun_flags=SUN, rebuild_x86=True,
                         write=False)


class TestUnsupportedFlagFailsTheBuild:
    """An unsupported flag must fail before anything is written."""

    def test_unsupported_flag_writes_nothing(self, tmp_path, fixtures_dir):
        shutil.copy(fixtures_dir / "sample.sparc.s", tmp_path / "t.sparc.s")
        (tmp_path / "t.f").write_text(
            (fixtures_dir / "trouble_sub.f").read_text())
        res = sets.analyze(tmp_path, "t", sun_flags=["-g", "-O", "-fPIC"],
                           rebuild_x86=True, write=True)
        assert res.verdict == "FAIL"
        assert any("unsupported flag" in p for p in res.problems)
        assert not (tmp_path / "t.new.x86.s").exists()
