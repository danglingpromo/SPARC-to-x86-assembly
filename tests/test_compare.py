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


if __name__ == "__main__":
    unittest.main()