import pathlib
import unittest

from f77port import asmparse
from f77port.asmparse import Kind, SPARC, X86
from f77port import compare

FIX = pathlib.Path(__file__).parent / "fixtures"


class TestParser(unittest.TestCase):
    def test_sparc_line_with_label_and_comment(self):
        lines = asmparse.parse(".LL2:\n\tfmuld\t%f2, %f0, %f6  ! multiply\n", SPARC)
        self.assertEqual(lines[0].label, ".LL2")
        self.assertEqual(lines[1].kind, Kind.INSTR)
        self.assertEqual(lines[1].mnemonic, "fmuld")
        self.assertEqual(lines[1].operands, ["%f2", "%f0", "%f6"])

    def test_x86_memory_operand_not_split(self):
        lines = asmparse.parse("\tmovsd\t-16(%rbp), %xmm0\n", X86)
        self.assertEqual(lines[0].operands, ["-16(%rbp)", "%xmm0"])

    def test_directive_recognised(self):
        lines = asmparse.parse("\t.section\t\".text\"\n", SPARC)
        self.assertEqual(lines[0].kind, Kind.DIRECTIVE)

    def test_blank_and_comment(self):
        lines = asmparse.parse("\n! hello\n", SPARC)
        self.assertEqual(lines[0].kind, Kind.BLANK)
        self.assertEqual(lines[1].kind, Kind.COMMENT)


class TestCompare(unittest.TestCase):
    def test_sample_ratios_ok_and_no_leaks(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "sample.x86.s").read_text())
        self.assertTrue(rep.leaks.clean, rep.leaks.leaks)
        # both must contain exactly one fmul and one fadd in the loop
        self.assertEqual(rep.ratios.sparc.get("fmul"), 1)
        self.assertEqual(rep.ratios.sparc.get("fadd"), 1)
        self.assertEqual(rep.ratios.x86.get("fmul"), 1)
        self.assertEqual(rep.ratios.x86.get("fadd"), 1)
        self.assertTrue(rep.ratios.ok, rep.render())

    def test_leaky_detected(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "leaky.x86.s").read_text())
        self.assertFalse(rep.leaks.clean)
        self.assertIn("fma", rep.leaks.leaks)
        self.assertIn("x87", rep.leaks.leaks)

    def test_transcendental_call_classified(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "leaky.x86.s").read_text())
        self.assertGreaterEqual(rep.x86_hist.counts.get(
            __import__("f77port.opclass", fromlist=["OpClass"]).OpClass.TRANSC_CALL, 0), 1)

    def test_loop_body_extracted_from_both(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "sample.x86.s").read_text())
        self.assertIsNotNone(rep.sparc_loop)
        self.assertIsNotNone(rep.x86_loop)
        self.assertIsNotNone(rep.loop_ratios)
        self.assertTrue(rep.loop_ratios.ok, rep.loop_ratios)

    def test_report_renders(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "sample.x86.s").read_text())
        text = rep.render()
        self.assertIn("f77port comparison report", text)


#: A SPARC reduction loop whose final `faddd` sits in the branch delay slot.
#: Slicing the body at the branch drops it, making the loop look like it has
#: one FP op where x86 has two -- a false "different computation" verdict.
DELAY_SLOT_SPARC = """
main:
        fmuld   %f8, %f12, %f8
.L2:
        fmuld   %f8, %f12, %f8
        addcc   %g1, -1, %g1
        bne,pt  %icc, .L2
         faddd  %f8, %f10, %f8
        ret
        nop
"""

#: The same loop from gfortran: no delay slot, both ops inside the body.
DELAY_SLOT_X86 = """
main:
        mulsd   %xmm2, %xmm0
.L2:
        mulsd   %xmm2, %xmm0
        addsd   %xmm1, %xmm0
        subl    $1, %eax
        jne     .L2
        ret
"""


class TestBranchDelaySlot(unittest.TestCase):
    """SPARC executes the instruction after a branch; the body must include it."""

    def test_sparc_delay_slot_counted_in_body(self):
        lines = asmparse.parse(DELAY_SLOT_SPARC, asmparse.SPARC)
        body = compare.dominant_body(lines, asmparse.SPARC)
        self.assertIsNotNone(body)
        # fmuld + the faddd in the delay slot
        self.assertEqual(body.fp_count, 2,
                         f"delay slot not counted: body has {body.fp_count} FP "
                         f"ops")

    def test_delay_slot_body_extends_past_branch(self):
        lines = asmparse.parse(DELAY_SLOT_SPARC, asmparse.SPARC)
        bodies = compare.loop_bodies(lines, asmparse.SPARC)
        self.assertTrue(bodies)
        body = bodies[0]
        last = body.lines[-1]
        self.assertIn("faddd", last.raw,
                      "body should end on the delay-slot instruction")

    def test_x86_unaffected(self):
        """x86 has no delay slot: the body must not swallow the `ret`."""
        lines = asmparse.parse(DELAY_SLOT_X86, asmparse.X86)
        body = compare.dominant_body(lines, asmparse.X86)
        self.assertIsNotNone(body)
        self.assertEqual(body.fp_count, 2)
        self.assertNotIn("ret", body.lines[-1].raw)

    def test_delay_slot_loop_compares_ok(self):
        rep = compare.build_report(DELAY_SLOT_SPARC, DELAY_SLOT_X86)
        self.assertIsNotNone(rep.loop_ratios)
        self.assertTrue(rep.loop_ratios.ok,
                        f"driver-loop verdict: {rep.loop_ratios}")


class TestBranchHeavyControlFlow(unittest.TestCase):
    """Binary search and arithmetic-IF chains are straight-line code that
    happens to contain backward branches.

    A real Sun f77 interpolator (bisection over a table plus three-way
    ``IF (expr) a, b, c`` at every node) produced 9-10 overlapping candidate
    "loop bodies" per listing. Taking the largest on each side compared two
    arbitrary, different regions, and the renderer printed

        loop ratio check: FAIL (worst deviation 0.254)
        VERDICT: PASS

    which is self-contradicting and destroys trust in the whole report. The
    loop check must only speak when it has found a genuine loop.
    """

    #: A backward branch to L1 whose span also contains a *second* backward
    #: branch (the inner loop). The whole span must be rejected; only the inner
    #: loop is a single-backward-branch body and that is what gets returned.
    NESTED = """
L1:
\tfmuld %f0, %f2, %f4
L2:
\tfaddd %f4, %f6, %f8
\tba L2
\tnop
\tba L1
\tnop
"""

    def test_nested_loop_does_not_return_the_outer_span(self):
        lines = asmparse.parse(self.NESTED, asmparse.SPARC)
        body = compare.loop_body_strict(lines, asmparse.SPARC)
        self.assertIsNotNone(body)
        # Inner loop only: fmuld at L1 is outside it.
        self.assertEqual(body.fp_count, 1,
                         f"returned the swallowing span, not the inner loop: "
                         f"fp_count={body.fp_count}")

    def test_genuine_loop_is_still_found(self):
        lines = asmparse.parse(DELAY_SLOT_SPARC, asmparse.SPARC)
        body = compare.loop_body_strict(lines, asmparse.SPARC)
        self.assertIsNotNone(body, "a real loop must not be rejected")
        self.assertGreater(body.fp_count, 0)


class TestLoopCheckNeverContradictsVerdict(unittest.TestCase):
    """A FAIL must never be printed under a PASS.

    On branch-heavy code the loop bodies are chosen heuristically, so their
    ratio delta is not evidence. Printing "loop ratio check: FAIL" directly
    above "VERDICT: PASS" made the whole report untrustworthy.
    """

    def test_untrusted_loop_check_is_reported_as_skipped(self):
        from tests.test_compare import DELAY_SLOT_SPARC, DELAY_SLOT_X86  # noqa
        rep = compare.build_report(DELAY_SLOT_SPARC, DELAY_SLOT_X86)
        self.assertTrue(rep.loop_trusted,
                        "a real driver loop should be trusted")

    def test_render_never_says_fail_for_heuristic_bodies(self):
        """Force untrusted selection and check the wording."""
        rep = compare.build_report(DELAY_SLOT_SPARC, DELAY_SLOT_X86)
        rep.loop_trusted = False          # simulate heuristic-only selection
        text = rep.render()
        self.assertIn("skipped", text)
        self.assertNotIn("loop ratio check: FAIL", text)


class TestReceipt(unittest.TestCase):
    """The one-line receipt is the hand-retypable output channel.

    It has to stay short enough to read out over a phone and carry the few
    facts that actually drive a decision: verdict, which variance ops leaked,
    the worst deviation and which class caused it, the op totals, the unroll
    factor, and the loop-body deviation.
    """

    def _receipt(self, sparc: str, x86: str, name: str = "t") -> str:
        return compare.build_report(sparc, x86).receipt(name)

    def test_pass_receipt_shape(self):
        line = self._receipt((FIX / "sample.sparc.s").read_text(),
                             (FIX / "sample.x86.s").read_text())
        self.assertTrue(line.startswith("t: PASS"), line)
        self.assertIn("mix=clean", line)
        self.assertIn("dev=0.000", line)
        self.assertIn("sp=", line)
        self.assertIn("x86=", line)
        self.assertIn("unf=", line)
        self.assertIn("loop=", line)

    def test_fail_receipt_names_leaks_and_offender(self):
        line = self._receipt((FIX / "sample.sparc.s").read_text(),
                             (FIX / "leaky.x86.s").read_text())
        self.assertIn("FAIL", line)
        self.assertIn("fma", line)
        # The worst-deviating class must be named, not just its magnitude.
        self.assertRegex(line, r"dev=[0-9.]+\([a-z_]+\)")

    def test_receipt_stays_short(self):
        """Under 100 characters even for the worst case we can construct."""
        line = self._receipt((FIX / "sample.sparc.s").read_text(),
                             (FIX / "leaky.x86.s").read_text())
        self.assertLess(len(line), 100, f"{len(line)} chars: {line}")

    def test_empty_receipt_is_not_pass(self):
        line = self._receipt("", "")
        self.assertIn("EMPTY", line)
        self.assertNotIn("PASS", line)


class TestVacuousInput(unittest.TestCase):
    """Empty or unparsable input must not look like a pass.

    Ratio and leak checks are both vacuously satisfied by zero operations, so
    before this guard a truncated file, a wrong file, or a non-SPARC dump
    produced a confident PASS on nothing.
    """

    def test_empty_listings_flagged(self):
        rep = compare.build_report("", "")
        self.assertTrue(rep.empty)
        self.assertIn("WARNING", rep.render())

    def test_garbage_listings_flagged(self):
        # Both sides unparsed: the report must not claim a comparison happened.
        rep = compare.build_report("not asm at all\n", "still not asm\n")
        self.assertTrue(rep.empty_side)
        self.assertRegex(rep.receipt("t"), r"unparsed=(both|sparc|x86)")

    def test_normal_listing_not_flagged(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "sample.x86.s").read_text())
        self.assertFalse(rep.empty)
        self.assertNotIn("WARNING", rep.render())


class TestWrongFileDiagnosis(unittest.TestCase):
    """A mis-supplied file must be named as such, not reported as a bad ratio.

    The failure mode this prevents, seen in practice:
        myFile: FAIL mix=clean dev=0.305(fadd) only=... sp=0 x86=59
    `sp=0` means the SPARC side parsed nothing. Reporting a deviation there
    reads like a real comparison and sends the reader looking for a rounding bug
    in a file that was never understood.
    """

    SPARC_OK = (FIX / "sample.sparc.s").read_text()
    X86_OK = (FIX / "sample.x86.s").read_text()

    def test_swapped_files_are_named(self):
        rep = compare.build_report(self.X86_OK, self.X86_OK)
        self.assertEqual(rep.swapped, "sparc-is-x86")
        line = rep.receipt("t")
        self.assertIn("swapped=sparc-is-x86", line)
        self.assertIn("rename", line)
        # Must not pretend to have compared ratios.
        self.assertNotIn("dev=", line)

    def test_integer_only_code_is_a_clean_pass(self):
        """A date routine has no FP in it. That is valid, not unparseable.

        The first version of the emptiness test equated 'zero FP operations'
        with 'not a listing', which reported perfectly good integer code as
        unreadable.
        """
        asm = (".globl mydate_\n"
               "mydate_:\n"
               "\tpushq %rbp\n"
               "\tmovq %rsp, %rbp\n"
               "\tcall idate_\n"
               "\tpopq %rbp\n"
               "\tret\n")
        rep = compare.build_report(asm, asm)
        self.assertTrue(rep.no_fp)
        self.assertEqual(rep.empty_side, "")
        self.assertIn("nofp=1", rep.receipt("d"))
        self.assertNotIn("unparsed", rep.receipt("d"))

    def test_prose_is_not_a_listing(self):
        """Prose classifies as INT by accident ('not', 'and', 'or' are x86).

        Without requiring label structure, a page of text passed as a clean
        no-FP result.
        """
        prose = "not asm at all\n###\n%d%d%d\nthe and or of it\n"
        rep = compare.build_report(prose, prose)
        self.assertFalse(rep.no_fp)
        self.assertEqual(rep.empty_side, "both")
        self.assertIn("unparsed", rep.receipt("p"))

    def test_build_log_is_named(self):
        """A wrapper that redirects compiler output into the .s file.

        Seen in practice:
            adate: EMPTY unparsed=both expect=asm-both first=sparc_compile_rc=0
        "unparsed=both" is true but says nothing about what to fix.
        """
        log = ("sparc_compile_rc=0\nsparc_compile_out=0\n"
               "f77 -g -O -S adate.f\nadate.f(12): Warning: nothing\n")
        rep = compare.build_report(log, log)
        self.assertEqual(rep.build_log, "both")
        line = rep.receipt("adate")
        self.assertIn("build-log=both", line)
        self.assertIn("not the .s listing", line)

    def test_real_listing_is_not_a_build_log(self):
        rep = compare.build_report(self.SPARC_OK, self.X86_OK)
        self.assertEqual(rep.build_log, "")

    def test_fortran_source_supplied_as_sparc(self):
        rep = compare.build_report((FIX / "sample.f").read_text(), self.X86_OK)
        self.assertEqual(rep.wrong_lang, "sparc")
        line = rep.receipt("t")
        self.assertIn("not-asm=sparc", line)
        self.assertIn("Fortran source", line)
        self.assertNotIn("dev=", line)

    def test_binary_supplied_as_sparc(self):
        rep = compare.build_report("\x7fELF" + "\x00" * 200, self.X86_OK)
        self.assertEqual(rep.binary, "sparc")
        line = rep.receipt("t")
        self.assertIn("not-text=sparc", line)
        self.assertNotIn("dev=", line)

    def test_empty_side_is_named(self):
        rep = compare.build_report("", self.X86_OK)
        self.assertEqual(rep.empty_side, "sparc")
        self.assertIn("unparsed=sparc", rep.receipt("t"))

    def test_fma_only_file_is_not_called_unparsed(self):
        """FMA lives in VARIANCE_CLASSES, not FP_CLASSES.

        A file containing only FMA leaks therefore has total_fp == 0. Treating
        that as 'unparsed' would hide the single most important diagnosis the
        tool makes, so the emptiness test uses total_ops instead.
        """
        rep = compare.build_report(self.SPARC_OK,
                                   (FIX / "leaky.x86.s").read_text())
        self.assertEqual(rep.empty_side, "")
        self.assertEqual(rep.swapped, "")
        line = rep.receipt("t")
        self.assertIn("fma", line)
        self.assertIn("dev=", line)

    def test_correct_files_report_normally(self):
        rep = compare.build_report(self.SPARC_OK, self.X86_OK)
        self.assertEqual((rep.empty_side, rep.swapped, rep.wrong_lang,
                          rep.binary), ("", "", "", ""))
        self.assertIn("dev=", rep.receipt("t"))


if __name__ == "__main__":
    unittest.main()
