"""Parsing of objdump -d disassembly, which is what the Sun machine produced.

The SPARC reference on the target machine was not `f77 -S` output. It was
objdump disassembly:

       0:  9d e3 bf a0     save  %sp, -0x60, %sp
       4:  83 a0 0a 22     fadds  %f0, %f2, %f4

Two things went wrong before this was handled, and both are worth keeping:

* _LABEL_RE matched "0:" as a numeric label, so the address became the label
  and the first instruction byte ("9d") became the mnemonic. The listing then
  appeared to contain no recognisable instruction, reported sp=0, and read as
  "the SPARC file is a build log" -- a completely wrong diagnosis of a file
  that was in fact perfect.

* The check has to run before the label rule for that reason. It cannot live
  inside _parse_instr, because _parse_line strips the label first.
"""

import unittest

from f77port import asmparse, compare  # noqa: F401  (compare used below)

OBJDUMP_SPARC = """\
bevale_():
       0:  9d e3 bf a0     save  %sp, -0x60, %sp
       4:  a1 00 00 00     add  %g0, %g0, %g0
       8:  83 a0 0a 22     fadds  %f0, %f2, %f4
       c:  85 a0 0a 44     fsubs  %f4, %f4, %f2
      10:  87 a0 0a 66     fmuls  %f6, %f6, %f6
      14:  89 a0 0a 88     fdivs  %f8, %f8, %f8
      18:  91 a0 0a 22     faddd  %f0, %f2, %f4
      1c:  81 c7 e0 08     ret
"""


def _lines(text):
    return asmparse.parse(text, asmparse.SPARC)


def _instrs(text):
    return [ln for ln in _lines(text) if ln.kind is asmparse.Kind.INSTR]


class TestObjdumpMnemonics(unittest.TestCase):
    def test_mnemonic_is_the_opcode_not_the_byte(self):
        """The first hex byte is instruction data, not the mnemonic."""
        names = [ln.mnemonic for ln in _instrs(OBJDUMP_SPARC)]
        for want in ("save", "add", "fadds", "fsubs", "fmuls", "fdivs",
                     "faddd", "ret"):
            self.assertIn(want, names, names)
        for bad in ("9d", "a1", "83", "85", "87", "89", "91", "81"):
            self.assertNotIn(bad, names, names)

    def test_address_is_not_treated_as_a_label(self):
        """'0:' must not become a label that hides the instruction."""
        for ln in _instrs(OBJDUMP_SPARC):
            self.assertEqual(ln.label, "", ln.raw)

    def test_operands_are_split(self):
        by_name = {ln.mnemonic: ln for ln in _instrs(OBJDUMP_SPARC)}
        self.assertEqual(by_name["save"].operands, ["%sp", "-0x60", "%sp"])
        self.assertEqual(by_name["fadds"].operands, ["%f0", "%f2", "%f4"])

    def test_fp_classes_are_recognised(self):
        h = compare.histogram(_lines(OBJDUMP_SPARC), asmparse.SPARC)
        self.assertEqual(h.total_fp, 5, h.counts)
        self.assertEqual(h.counts.get(
            __import__("f77port.opclass", fromlist=["OpClass"]).OpClass.FADD), 2)


class TestObjdumpDoesNotBreakNormalAssembly(unittest.TestCase):
    """The regex must not swallow ordinary `f77 -S` output."""

    NORMAL = """\
\t.file   "x.f"
\t.section        ".text"
\t.global f_
f_:
\t save  %sp, -0x60, %sp
\t fadds %f0, %f2, %f4
\t ret
\t restore
"""

    def test_normal_listing_still_parses(self):
        names = [ln.mnemonic for ln in _instrs(self.NORMAL)]
        self.assertIn("save", names, names)
        self.assertIn("fadds", names, names)

    def test_normal_listing_keeps_its_labels(self):
        labels = [ln.label for ln in _lines(self.NORMAL)
                  if ln.kind is asmparse.Kind.LABEL]
        self.assertIn("f_", labels)

    def test_x86_listing_not_affected(self):
        x86 = "\tmovss\t(%rdi), %xmm0\n\tmulss\t%xmm1, %xmm0\n"
        lines = asmparse.parse(x86, asmparse.X86)
        names = [ln.mnemonic for ln in lines
                 if ln.kind is asmparse.Kind.INSTR]
        self.assertEqual(names, ["movss", "mulss"])


class TestDashSeparatedHex(unittest.TestCase):
    """Some objdump builds group bytes with a dash on 64-bit."""

    DASHED = """\
   0:   9d-e3-bf-a0     save  %sp, -0x60, %sp
   4:   83-a0-0a-22     fadds  %f0, %f2, %f4
"""

    def test_dashed_bytes_parse(self):
        names = [ln.mnemonic for ln in _instrs(self.DASHED)]
        self.assertIn("save", names, names)
        self.assertIn("fadds", names, names)


if __name__ == "__main__":
    unittest.main()