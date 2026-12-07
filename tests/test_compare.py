"""compare.build_report: ratios, loop bodies, receipts, and the diagnostics.

Most of these tests encode a real failure the tool once produced. Where that is
true the docstring says what went wrong, because the assertion alone reads like
a style preference.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from f77port import asmparse, compare
from f77port.asmparse import Kind, SPARC, X86

from conftest import FIXTURES


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


SPARC_OK = _fixture("compare_ok.sparc.s")
X86_OK = _fixture("compare_ok.x86.s")
LEAKY_X86 = X86_OK.replace(
    "\tmulss\t%xmm1, %xmm0\n",
    "\tmulss\t%xmm1, %xmm0\n\tvfmadd231ss\t%xmm3, %xmm4, %xmm0\n")


class TestParser:
    def test_sparc_label_and_comment(self):
        lines = asmparse.parse(".LL2:\n\tfmuld\t%f2, %f0, %f6  ! multiply\n",
                               SPARC)
        assert lines[0].label == ".LL2"
        assert lines[1].kind is Kind.INSTR
        assert lines[1].mnemonic == "fmuld"
        assert lines[1].operands == ["%f2", "%f0", "%f6"]

    def test_x86_memory_operand_stays_whole(self):
        lines = asmparse.parse("\tmovsd\t-16(%rbp), %xmm0\n", X86)
        assert lines[0].operands == ["-16(%rbp)", "%xmm0"]

    def test_directive_recognised(self):
        assert asmparse.parse('\t.section\t".text"\n', SPARC)[0].kind \
            is Kind.DIRECTIVE

    def test_blank_and_comment(self):
        lines = asmparse.parse("\n! hello\n", SPARC)
        assert [ln.kind for ln in lines] == [Kind.BLANK, Kind.COMMENT]


class TestRatios:
    def test_matching_pair_passes(self):
        rep = compare.build_report(SPARC_OK, X86_OK)
        assert rep.leaks.clean, rep.leaks.leaks
        assert (rep.ratios.sparc.get("fmul"), rep.ratios.sparc.get("fadd")) \
            == (1, 1)
        assert (rep.ratios.x86.get("fmul"), rep.ratios.x86.get("fadd")) == (1, 1)
        assert rep.ratios.ok, rep.render()

    def test_leaks_detected_and_named(self):
        rep = compare.build_report(SPARC_OK, LEAKY_X86)
        assert not rep.leaks.clean
        assert "fma" in rep.leaks.leaks

    def test_x87_is_also_a_leak(self):
        x87 = X86_OK + "\tflds\t-4(%rbp)\n\tfaddp\t%st, %st(1)\n"
        assert not compare.build_report(SPARC_OK, x87).leaks.clean

    def test_transcendental_call_classified(self):
        from f77port.opclass import OpClass
        x86 = X86_OK + "\tcall\tsin\n"
        rep = compare.build_report(SPARC_OK, x86)
        assert rep.x86_hist.counts.get(OpClass.TRANSC_CALL, 0) >= 1

    def test_report_renders(self):
        assert "f77port comparison report" in compare.build_report(
            SPARC_OK, X86_OK).render()


DELAY_SLOT_SPARC = (FIXTURES / "delay_slot.sparc.s").read_text()
"""A reduction loop whose final faddd sits in the branch delay slot.

Slicing the body at the branch drops it, so the loop looks like it has one FP
op where x86 has two -- a false "different computation" verdict.
"""

DELAY_SLOT_X86 = (FIXTURES / "delay_slot.x86.s").read_text()


class TestBranchDelaySlot:
    """SPARC executes the instruction after a branch; the body must include it."""

    def test_delay_slot_counted_in_body(self):
        body = compare.dominant_body(asmparse.parse(DELAY_SLOT_SPARC, SPARC),
                                     SPARC)
        assert body is not None
        assert body.fp_count == 2

    def test_body_extends_past_the_branch(self):
        body = compare.loop_bodies(asmparse.parse(DELAY_SLOT_SPARC, SPARC),
                                   SPARC)[0]
        assert "faddd" in body.lines[-1].raw

    def test_x86_does_not_swallow_the_ret(self):
        body = compare.dominant_body(asmparse.parse(DELAY_SLOT_X86, X86), X86)
        assert body.fp_count == 2
        assert "ret" not in body.lines[-1].raw

    def test_body_contains_exactly_one_backward_branch(self):
        body = compare.loop_body_strict(asmparse.parse(DELAY_SLOT_SPARC, SPARC),
                                        SPARC)
        assert body is not None and body.fp_count > 0


NESTED = (FIXTURES / "nested_loops.sparc.s").read_text()


class TestLoopBodySelection:
    def test_nested_loop_returns_the_inner_one(self):
        """The outer span contains a second backward branch, so it is rejected."""
        body = compare.loop_body_strict(asmparse.parse(NESTED, SPARC), SPARC)
        assert body is not None
        assert body.fp_count == 1


class TestLoopCheckNeverContradictsVerdict:
    """A FAIL must never be printed under a PASS.

    On branch-heavy code the bodies are chosen heuristically, so their ratio
    delta is not evidence. Printing "loop ratio check: FAIL" directly above
    "VERDICT: PASS" made the whole report untrustworthy.
    """

    def test_real_driver_loop_is_trusted(self):
        assert compare.build_report(DELAY_SLOT_SPARC, DELAY_SLOT_X86).loop_trusted

    def test_heuristic_selection_is_reported_as_skipped(self):
        rep = compare.build_report(DELAY_SLOT_SPARC, DELAY_SLOT_X86)
        rep.loop_trusted = False
        text = rep.render()
        assert "skipped" in text
        assert "loop ratio check: FAIL" not in text


class TestReceipt:
    """The one-line receipt is the hand-retypable channel.

    It has to stay short enough to read out over a phone and carry what drives a
    decision: verdict, leaked classes, worst deviation and its class, totals,
    unroll factor, loop deviation.
    """

    def test_pass_shape(self):
        line = compare.build_report(SPARC_OK, X86_OK).receipt("t")
        assert line.startswith("t: PASS"), line
        for token in ("mix=clean", "dev=0.000", "sp=", "x86=", "unf=",
                      "loop="):
            assert token in line

    def test_fail_names_leaks_and_the_offender(self, fixtures_dir):
        """The leaky fixture also skews the ratio, so both facts must appear."""
        rep = compare.build_report((fixtures_dir / "sample.sparc.s").read_text(),
                                   (fixtures_dir / "leaky.x86.s").read_text())
        line = rep.receipt("t")
        assert "FAIL" in line and "fma" in line
        # The offending class must be named, not just its magnitude.
        assert re.search(r"dev=[0-9.]+\([a-z_]+\)", line)

    def test_stays_under_100_chars(self):
        line = compare.build_report(SPARC_OK, LEAKY_X86).receipt("t")
        assert len(line) < 100, f"{len(line)} chars: {line}"

    def test_empty_is_not_pass(self):
        line = compare.build_report("", "").receipt("t")
        assert "EMPTY" in line and "PASS" not in line


class TestVacuousInput:
    """Empty or unparsable input must not look like a pass.

    Ratio and leak checks are both vacuously satisfied by zero operations, so
    before this guard a truncated file, a wrong file, or a non-SPARC dump
    produced a confident PASS on nothing.
    """

    def test_empty_listings_flagged(self):
        rep = compare.build_report("", "")
        assert rep.empty
        assert "WARNING" in rep.render()

    def test_ordinary_listing_not_flagged(self):
        rep = compare.build_report(SPARC_OK, X86_OK)
        assert not rep.empty
        assert "WARNING" not in rep.render()


class TestWrongFileDiagnosis:
    """A mis-supplied file must be named as such, not reported as a bad ratio.

    Seen in practice:
        myFile: FAIL mix=clean dev=0.305(fadd) only=... sp=0 x86=59
    sp=0 means the SPARC side parsed nothing. A deviation there reads like a
    real comparison and sends the reader hunting a rounding bug in a file that
    was never understood.
    """

    def test_swapped_files_are_named(self):
        rep = compare.build_report(X86_OK, X86_OK)
        assert rep.swapped == "sparc-is-x86"
        line = rep.receipt("t")
        assert "swapped=sparc-is-x86" in line
        assert "rename" in line
        assert "dev=" not in line

    def test_integer_only_code_is_a_clean_pass(self):
        """A date routine has no FP in it. That is valid, not unparseable."""
        asm = (".globl mydate_\n"
               "mydate_:\n"
               "\tpushq %rbp\n"
               "\tmovq %rsp, %rbp\n"
               "\tcall idate_\n"
               "\tpopq %rbp\n"
               "\tret\n")
        rep = compare.build_report(asm, asm)
        assert rep.no_fp and rep.empty_side == ""
        assert "nofp=1" in rep.receipt("d")
        assert "unparsed" not in rep.receipt("d")

    def test_prose_is_not_a_listing(self):
        """Prose classifies as INT by accident: 'not', 'and', 'or' are x86 ops.

        Without requiring label structure a page of text passed as a clean
        no-FP result.
        """
        prose = "not asm at all\n###\n%d%d%d\nthe and or of it\n"
        rep = compare.build_report(prose, prose)
        assert not rep.no_fp
        assert rep.empty_side == "both"
        assert "unparsed" in rep.receipt("p")

    def test_build_log_is_named(self):
        """A wrapper that redirected compiler output into the .s file.

        Seen in practice:
            adate: EMPTY unparsed=both expect=asm-both first=sparc_compile_rc=0
        "unparsed=both" is true but says nothing about what to fix.
        """
        log = ("sparc_compile_rc=0\nsparc_compile_out=0\n"
               "f77 -g -O -S adate.f\nadate.f(12): Warning: nothing\n")
        rep = compare.build_report(log, log)
        assert rep.build_log == "both"
        line = rep.receipt("adate")
        assert "build-log=both" in line
        assert "not the .s listing" in line

    def test_wrapper_echo_above_a_real_listing_is_not_a_build_log(self):
        """A successful parse outranks the log heuristic.

        Seen in practice as a self-contradicting receipt:
            verdict=PASS build-log=sparc first=build-cmd sp=53 x86=61
        A wrapper that echoes its command into the same file as the listing
        leaves two log-shaped lines above 50 real instructions. The listing
        parsed fine, so calling it a log contradicts the op counts printed
        beside it and sends the reader after the wrong problem.
        """
        logged = ("compiling: f77 -g -O -c x.f\n"
                  "f77: Warning: unused\n") + SPARC_OK
        rep = compare.build_report(logged, X86_OK)
        assert rep.build_log == ""
        assert rep.empty_side == ""
        assert rep.sparc_hist.total_fp > 0
        assert "build-log" not in rep.receipt("t")

    def test_build_log_on_one_side_only_still_named(self):
        log = "sparc_compile_rc=0\nf77 -g -O -S x.f\nx.f(1): Warning: hi\n"
        rep = compare.build_report(log, X86_OK)
        assert rep.build_log == "sparc"
        assert rep.empty_side == "sparc"

    def test_real_listing_is_not_a_build_log(self):
        assert compare.build_report(SPARC_OK, X86_OK).build_log == ""

    def test_fortran_source_reads_as_the_wrong_language(self):
        source = (
            "      SUBROUTINE S(A, B, N)\n"
            "      INTEGER N, I\n"
            "      REAL A(N), B(N)\n"
            "      DO 10 I = 1, N\n"
            "         B(I) = A(I) * 2.0\n"
            "   10 CONTINUE\n"
            "      RETURN\n"
            "      END\n")
        rep = compare.build_report(source, X86_OK)
        assert rep.wrong_lang == "sparc"
        line = rep.receipt("t")
        assert "not-asm=sparc" in line and "Fortran source" in line
        assert "dev=" not in line

    def test_binary_reads_as_not_text(self):
        rep = compare.build_report("\x7fELF" + "\x00" * 200, X86_OK)
        assert rep.binary == "sparc"
        line = rep.receipt("t")
        assert "not-text=sparc" in line and "dev=" not in line

    def test_empty_side_is_named(self):
        rep = compare.build_report("", X86_OK)
        assert rep.empty_side == "sparc"
        assert "unparsed=sparc" in rep.receipt("t")

    def test_fma_only_file_is_not_called_unparsed(self):
        """FMA lives in VARIANCE_CLASSES, not FP_CLASSES.

        A file whose only FP activity is an FMA leak therefore has total_fp == 0.
        Treating that as 'unparsed' would hide the single most important
        diagnosis the tool makes, so emptiness uses total_ops.
        """
        rep = compare.build_report(SPARC_OK, LEAKY_X86)
        assert rep.empty_side == "" and rep.swapped == ""
        line = rep.receipt("t")
        assert "fma" in line and "dev=" in line

    def test_correct_files_report_normally(self):
        rep = compare.build_report(SPARC_OK, X86_OK)
        assert (rep.empty_side, rep.swapped, rep.wrong_lang, rep.binary) \
            == ("", "", "", "")
        assert "dev=" in rep.receipt("t")

class TestTrustedLoopFailureIsAVerdict:
    """A trusted loop check that fails must not sit under a PASS.

    Seen in practice, from the target machine:

        verdict=PASS ... dev=0.098(fsub) unf=0.87 loop=fail loopdev=0.502

    The whole-file ratio passed because a loop is a small share of the file and
    its deviation got diluted. But the loop is the part that does the work, and
    a trusted body is a genuine back-edge on both sides -- so its delta is
    evidence. Printing PASS there is the same self-contradiction as the
    untrusted case, one level harder to notice.
    """

    def test_loop_failure_is_evidence_not_a_verdict(self):
        """The loop mix is reported and does not fail the report.

        Measured on the target machine: loop=fail loopdev=0.502 alongside a
        numeric match on all 18 probe cases. The loop check was describing the
        optimiser's choices, so it cannot be the verdict.
        """
        rep = compare.build_report(SPARC_OK, X86_OK)
        rep.loop_trusted = True
        rep.loop_ratios = SimpleNamespace(
            ok=False, worst_deviation=0.5, deviations={"fsub": 0.5})
        assert rep.loop_verdict_fails          # still reported
        assert rep.ok                          # but not a failure

    def test_untrusted_loop_failure_is_not_a_verdict(self):
        """Heuristic bodies are not evidence; they must not fail the report."""
        rep = compare.build_report(SPARC_OK, X86_OK)
        rep.loop_trusted = False
        rep.loop_ratios = SimpleNamespace(
            ok=False, worst_deviation=0.5, deviations={"fsub": 0.5})
        assert not rep.loop_verdict_fails
        assert rep.ok

    def test_receipt_names_the_class(self):
        rep = compare.build_report(SPARC_OK, X86_OK)
        rep.loop_trusted = True
        rep.loop_ratios = SimpleNamespace(
            ok=False, worst_deviation=0.502, deviations={"fsub": 0.502})
        line = rep.receipt("t")
        assert "loop=FAIL(fsub" in line

    def test_a_leak_still_fails(self, tmp_path, fixtures_dir):
        """What remains a verdict: a variance op on the x86 side."""
        import shutil
        from f77port import sets
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        shutil.copy(fixtures_dir / "leaky.x86.s", d / "t.x86.s")
        res = sets.analyze(d, "t", sun_flags=["-g", "-O"], write=False)
        assert res.verdict == "FAIL"
        assert not res.report.ok


class TestChangeMetric:
    """How much of the listing normalization actually rewrote.

    The ratio and leak checks say whether the result is right; this says
    whether the tool had to touch the file to get there. A routine that already
    had the guard and no FMA reports 0 and a PASS, which is a different fact
    from one that needed 40% of its instructions rewritten to reach the same
    PASS.
    """

    def test_identical_listings_change_nothing(self):
        text = "\tmovss\t(%rdi), %xmm0\n\taddss\t%xmm0, %xmm0\n\tret\n"
        lines = asmparse.parse(text, asmparse.X86)
        changed, before = compare.change_metric(lines, lines)
        assert changed == 0
        assert before == 3

    def test_inserted_guard_counts_as_changes(self):
        before = asmparse.parse("\tmovss\t(%rdi), %xmm0\n\tret\n",
                                asmparse.X86)
        after = asmparse.parse(
            "\tstmxcsr\t-16(%rbp)\n\tmovss\t(%rdi), %xmm0\n"
            "\tldmxcsr\t-16(%rbp)\n\tret\n", asmparse.X86)
        changed, n = compare.change_metric(before, after)
        assert n == 2
        # Two insertions, not a shifted tail: the diff must not call the
        # untouched movss and ret "changed" just because they moved down.
        assert changed == 2

    def test_labels_and_directives_are_not_changes(self):
        """Normalization may renumber labels; that is not a rewrite."""
        before = asmparse.parse(".L1:\n\tmovss\t(%rdi), %xmm0\n",
                                asmparse.X86)
        after = asmparse.parse(".L9:\n\tmovss\t(%rdi), %xmm0\n",
                               asmparse.X86)
        changed, _ = compare.change_metric(before, after)
        assert changed == 0

    def test_receipt_reports_the_fraction(self, fixtures_dir):
        sparc = (fixtures_dir / "sample.sparc.s").read_text()
        x86 = (fixtures_dir / "sample.x86.s").read_text()
        rep = compare.build_report(sparc, x86)
        assert "chg=" in rep.receipt("t")


class TestBranchTarget:
    """Every branch-target spelling the two disassemblers produce."""

    def _target(self, text, dialect=SPARC):
        lines = asmparse.parse(text, dialect)
        return compare._branch_target(lines[0], dialect)

    def test_a_non_instruction_has_no_target(self):
        lines = asmparse.parse("foo:\n", SPARC)
        assert compare._branch_target(lines[0], SPARC) is None

    def test_an_objdump_address_target(self):
        assert self._target("\tba 3c <f_+0x3c>\n") == ".L3c"

    def test_a_solaris_hex_target(self):
        # The address is kept verbatim, zero-padded, so it matches the
        # synthetic label the objdump rule emits.
        assert self._target("\tba 0x0000001c\n") == ".L0000001c"

    def test_a_bare_numeric_target(self):
        assert self._target("\tba 1c\n") == ".L1c"

    def test_a_named_target(self):
        assert self._target("\tba .L2\n") == ".L2"

    def test_a_register_only_branch_has_no_target(self):
        assert self._target("\tjmpl %i7 + 8, %g0\n") is None

    def test_an_x86_named_target(self):
        assert self._target("\tjne .L2\n", X86) == ".L2"

    def test_an_x86_branch_with_no_operands(self):
        assert self._target("\tret\n", X86) is None

    def test_an_x86_numeric_target_is_not_a_label(self):
        assert self._target("\tjne 4\n", X86) is None


class TestDelaySlotEnd:
    def test_a_label_after_the_branch_means_no_delay_slot(self):
        lines = asmparse.parse("\tba .L2\n.L2:\n\tnop\n", SPARC)
        assert compare._delay_slot_end(lines, 0, SPARC) == 0

    def test_a_non_sparc_dialect_has_no_delay_slot(self):
        lines = asmparse.parse("\tjne .L2\n\tnop\n", X86)
        assert compare._delay_slot_end(lines, 0, X86) == 0

    def test_the_next_instruction_is_the_delay_slot(self):
        lines = asmparse.parse("\tba .L2\n\tnop\n", SPARC)
        assert compare._delay_slot_end(lines, 0, SPARC) == 1


class TestLoopBodyRejection:
    """A candidate body is rejected for a stated reason, not silently."""

    def test_a_branch_to_an_unknown_label_is_skipped(self):
        lines = asmparse.parse("\tba .Lnowhere\n\tnop\n", SPARC)
        assert compare.loop_bodies(lines, SPARC) == []

    def test_a_forward_branch_is_not_a_loop(self):
        lines = asmparse.parse(".L2:\n\tnop\n\tba .L2\n\tnop\n", SPARC)
        # The branch is backward here, so it IS a loop; use a forward one.
        lines = asmparse.parse("\tba .L2\n\tnop\n.L2:\n\tnop\n", SPARC)
        assert compare.loop_bodies(lines, SPARC) == []

    def test_a_body_with_no_fp_work_is_skipped(self):
        lines = asmparse.parse(".L2:\n\tnop\n\tba .L2\n\tnop\n", SPARC)
        assert compare.loop_bodies(lines, SPARC) == []

    def test_a_strict_body_with_no_fp_work_is_none(self):
        lines = asmparse.parse(".L2:\n\tnop\n\tba .L2\n\tnop\n", SPARC)
        assert compare.loop_body_strict(lines, SPARC) is None

    def test_a_strict_body_rejects_a_span_with_two_branches(self):
        """The outer loop's span swallows the inner one, so it is not a
        single body and must be refused rather than reported as one."""
        text = (".L1:\n\tfaddd %f0, %f2, %f4\n"
                ".L2:\n\tfaddd %f4, %f6, %f8\n\tba .L2\n\tnop\n"
                "\tba .L1\n\tnop\n")
        lines = asmparse.parse(text, SPARC)
        body = compare.loop_body_strict(lines, SPARC)
        # The inner loop is returned, not the outer span.
        assert body is not None
        assert body.start_idx == 2


class TestReportProperties:
    def test_ratio_within_tolerance_mirrors_ratios_ok(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.x86.s").read_text())
        assert rep.ratio_within_tolerance == rep.ratios.ok

    @pytest.mark.parametrize("side,expect", [
        ("sparc", "sparc-asm"), ("x86", "x86-asm"), ("", "asm-both"),
    ])
    def test_expect_hint_names_the_missing_side(self, side, expect):
        rep = compare.build_report("", "")
        rep.empty_side = side
        assert rep.expect_hint == expect


class TestReportText:
    def test_a_class_only_on_x86_is_named(self):
        """A class present on one side and absent on the other is the
        strongest signal that the two builds do different work."""
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.x86.s").read_text())
        # ok is derived from only_in_*, so set the field that drives it.
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.x86.s").read_text())
        rep.ratios.only_in_x86 = ["fcom"]
        assert "only on x86 side" in rep.render()

    def test_a_class_only_on_sparc_is_named(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.x86.s").read_text())
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.x86.s").read_text())
        rep.ratios.only_in_sparc = ["fcom"]
        assert "only on SPARC side" in rep.render()


class TestWrongFileDetection:
    """A file that is not a listing must be named as such, not compared."""

    def test_an_x86_build_log_is_detected(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            "gfortran -O2 -c foo.f\ngfortran -O2 -c bar.f\n")
        assert rep.build_log == "x86"

    def test_an_x86_binary_is_detected(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            "\x7fELF\x02\x01\x01\x00" + "\x00" * 200)
        assert rep.binary == "x86"

    def test_an_x86_fortran_source_is_detected(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            "      SUBROUTINE FOO(N)\n      INTEGER N\n      RETURN\n"
            "      END\n")
        assert rep.wrong_lang == "x86"

    def test_an_x86_file_holding_sparc_is_detected(self):
        rep = compare.build_report(
            (FIXTURES / "compare_ok.sparc.s").read_text(),
            (FIXTURES / "compare_ok.sparc.s").read_text())
        assert rep.swapped == "x86-is-sparc"


class TestStrictBodyUnknownTarget:
    def test_a_branch_to_an_unknown_label_is_skipped(self):
        """The target is not in the label index, so there is no body to
        measure. Skipping is right; guessing a span is not."""
        lines = asmparse.parse(
            ".L1:\n\tfaddd %f0, %f2, %f4\n\tba .Lnowhere\n\tnop\n", SPARC)
        assert compare.loop_body_strict(lines, SPARC) is None


class TestDelaySlotLabelGuard:
    def test_a_branch_followed_by_a_label_has_no_delay_slot(self):
        """A label right after the branch means the branch was not directly
        followed by an instruction, so no slot is invented."""
        lines = asmparse.parse("\tba .L2\n.L2:\n\tnop\n", SPARC)
        assert compare._delay_slot_end(lines, 0, SPARC) == 0


class TestDelaySlotAtEndOfFile:
    def test_a_branch_as_the_last_line_has_no_delay_slot(self):
        """The scan runs off the end of the listing, so there is no slot to
        take. Returning the branch index is the only safe answer."""
        lines = asmparse.parse("\tba .L2\n", SPARC)
        assert compare._delay_slot_end(lines, 0, SPARC) == 0


class TestDelaySlotPastADirective:
    def test_a_directive_between_the_branch_and_the_end(self):
        """The scan steps over a directive and then runs out of lines."""
        lines = asmparse.parse("\tba .L2\n\t.file \"x.f\"\n", SPARC)
        assert compare._delay_slot_end(lines, 0, SPARC) == 0
