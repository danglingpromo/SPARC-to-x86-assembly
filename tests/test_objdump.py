"""Parsing of objdump -d disassembly, which is what the Sun machine produces.

The SPARC reference on the target machine is not ``f77 -S`` output — that
compiler rejects ``-S``. It is:

    f77 ... -c file.f -o file.o
    objdump -d file.o > file.sparc.s

which looks like this:

       0:  9d e3 bf a0     save  %sp, -0x60, %sp
       4:  83 a0 0a 22     fadds  %f0, %f2, %f4

Three things went wrong before this was handled:

* ``_LABEL_RE`` matched ``0:`` as a numeric label, so the address became the
  label and the first instruction byte (``9d``) became the mnemonic. The
  listing then held no recognisable instruction, reported ``sp=0``, and was
  diagnosed as a build log — a completely wrong reading of a perfect file.

* The header lines ``file format elf32-sparc`` and ``Disassembly of section``
  parsed as instructions and inflated every count.

* objdump never labels a branch target: ``bne %icc, 3c <f_+0x3c>`` refers to
  an address no line defines, so loop detection found nothing.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import asmparse, compare
from f77port.opclass import OpClass

#: Sample listings, read from disk. A listing in a Python string cannot be run
#: through the real objdump, and it drifts from the format the tool sees.
FIXTURES = pathlib.Path(__file__).parent / "fixtures"

#: A short objdump body: real addresses, real byte groups, real mnemonics.
DIGITS = (FIXTURES / "objdump_digits.sparc.s").read_text()
LOOP = (FIXTURES / "objdump_loop.sparc.s").read_text()
HEADER = (FIXTURES / "objdump_header.sparc.s").read_text()

#: Ordinary `f77 -S` output, which the objdump handling must not disturb.
NORMAL = (FIXTURES / "normal.sparc.s").read_text()


def parse_sparc(text):
    return asmparse.parse(text, asmparse.SPARC)


def instrs(text):
    return [ln for ln in parse_sparc(text)
            if ln.kind is asmparse.Kind.INSTR]


def labels(text):
    return [ln.label for ln in parse_sparc(text)
            if ln.kind is asmparse.Kind.LABEL]


class TestMnemonics:
    def test_mnemonic_is_the_opcode_not_the_byte(self):
        """The first hex byte is instruction data, not the mnemonic."""
        names = [ln.mnemonic for ln in instrs(DIGITS)]
        for want in ("save", "add", "fadds", "fsubs", "fmuls", "fdivs",
                     "faddd", "ret"):
            assert want in names, names
        for bad in ("9d", "a1", "83", "85", "87", "89", "91", "81"):
            assert bad not in names, names

    def test_operands_are_split(self):
        by_name = {ln.mnemonic: ln for ln in instrs(DIGITS)}
        assert by_name["save"].operands == ["%sp", "-0x60", "%sp"]
        assert by_name["fadds"].operands == ["%f0", "%f2", "%f4"]

    def test_address_is_not_a_label(self):
        assert all(ln.label == "" for ln in instrs(DIGITS))


class TestLabels:
    def test_function_label_recognised(self):
        assert "f_" in labels(DIGITS)

    def test_header_lines_are_not_instructions(self):
        h = compare.histogram(parse_sparc(HEADER), asmparse.SPARC)
        # one save, nothing from the "file format" / "Disassembly" lines
        assert h.has_instructions
        assert h.total_ops == 1, h.counts

    def test_loop_target_gets_a_synthetic_label(self):
        assert ".L4" in labels(LOOP), labels(LOOP)


class TestClassification:
    def test_fp_classes_are_recognised(self):
        h = compare.histogram(parse_sparc(DIGITS), asmparse.SPARC)
        assert h.counts[OpClass.FADD] == 2       # fadds + faddd
        assert h.counts[OpClass.FSUB] == 1
        assert h.counts[OpClass.FMUL] == 1
        assert h.counts[OpClass.FDIV] == 1

    @pytest.mark.parametrize("m,n", [("fadds", 1), ("faddd", 1)])
    def test_both_precisions_count(self, m, n):
        h = compare.histogram(parse_sparc(DIGITS), asmparse.SPARC)
        assert h.counts[OpClass.FADD] >= n


class TestLoops:
    def test_loop_body_is_found(self):
        bodies = compare.loop_bodies(parse_sparc(LOOP), asmparse.SPARC)
        assert len(bodies) == 1, bodies
        assert bodies[0].fp_count == 2

    def test_branch_target_strips_the_symbol_annotation(self):
        br = [ln for ln in instrs(LOOP) if ln.mnemonic == "bne"]
        assert len(br) == 1
        assert compare._branch_target(br[0], asmparse.SPARC) == ".L4"


class TestDoesNotBreakNormalAssembly:
    def test_normal_listing_still_parses(self):
        names = [ln.mnemonic for ln in instrs(NORMAL)]
        assert "save" in names
        assert "fadds" in names

    def test_normal_listing_keeps_its_labels(self):
        assert "f_" in labels(NORMAL)

    def test_x86_listing_unaffected(self):
        names = [ln.mnemonic
                 for ln in asmparse.parse("\tmovss\t(%rdi), %xmm0\n", asmparse.X86)
                 if ln.kind is asmparse.Kind.INSTR]
        assert names == ["movss"]


def test_dash_separated_bytes():
    """Some objdump builds group bytes with dashes on 64-bit targets."""
    text = ("   0:   9d-e3-bf-a0     save  %sp, -0x60, %sp\n"
            "   4:   83-a0-0a-22     fadds  %f0, %f2, %f4\n")
    names = [ln.mnemonic for ln in instrs(text)]
    assert "save" in names
    assert "fadds" in names