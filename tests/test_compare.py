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
        rep = compare.build_report("not asm at all\n", "still not asm\n")
        self.assertTrue(rep.empty)

    def test_normal_listing_not_flagged(self):
        rep = compare.build_report(
            (FIX / "sample.sparc.s").read_text(),
            (FIX / "sample.x86.s").read_text())
        self.assertFalse(rep.empty)
        self.assertNotIn("WARNING", rep.render())


if __name__ == "__main__":
    unittest.main()
