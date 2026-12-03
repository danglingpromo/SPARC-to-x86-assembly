"""Solaris ``dis`` output, which is the only disassembler on the target box.

Solaris has no objdump. ``dis`` prints a 0x-prefixed address and a single packed
instruction word:

    0x00000000:       9de3bfa0   save       %sp, -96, %sp

Before this was handled the hex word was read as the mnemonic, so every
instruction classified as OTHER and a good Solaris listing reported as
"unparsed" -- the same failure the objdump rule exists to prevent.
"""

from __future__ import annotations

import pytest

from f77port import asmparse, compare
from f77port.asmparse import Kind

DIS = """\
.disassembly
.text
trouble_:
0x00000000:       9de3bfa0   save       %sp, -96, %sp
0x00000004:       a10c2001   sll        %l0, 1, %l0
0x00000008:       c2000000   ld         [%o0], %f0
0x0000000c:       c4012000   ld         [%o4], %g2
0x00000010:       a18c2001   fadds      %f0, %f1, %f2
0x00000014:       81c7e008   ret
0x00000018:       91e82000   restore    %sp, %g0, %sp
"""

LOOP = """\
0x00000000:       9de3bfa0   save       %sp, -96, %sp
0x00000004:       a18c2001   fadds      %f0, %f1, %f2
0x00000008:       40bfffde   b          0x00000004
0x0000000c:       01000000   nop
0x00000010:       81c7e008   ret
"""


def instrs(text):
    return [ln for ln in asmparse.parse(text, asmparse.SPARC)
            if ln.kind is Kind.INSTR]


class TestDisParsing:
    def test_address_is_not_the_mnemonic(self):
        """The 0x address and the packed word must both be stripped."""
        first = instrs(DIS)[0]
        assert first.mnemonic == "save"
        assert first.operands == ["%sp", "-96", "%sp"]

    def test_no_hex_word_leaks_into_operands(self):
        """A stale 8-hex-digit operand would mean the word was not consumed."""
        for ln in instrs(DIS):
            for op in ln.operands:
                bare = op.strip()
                assert not (len(bare) == 8 and all(c in "0123456789abcdef"
                                                   for c in bare)), ln.raw

    def test_every_line_is_decoded(self):
        assert [ln.mnemonic for ln in instrs(DIS)] == [
            "save", "sll", "ld", "ld", "fadds", "ret", "restore"]

    def test_function_symbol_label_recognised(self):
        labels = [ln.label for ln in asmparse.parse(DIS, asmparse.SPARC)
                  if ln.kind is Kind.LABEL]
        assert "trouble_" in labels

    def test_registerless_instruction_has_no_operands(self):
        ret = [ln for ln in instrs(DIS) if ln.mnemonic == "ret"][0]
        assert ret.operands == []

    def test_colon_in_address_does_not_make_a_label(self):
        """``0x00000000:`` looks like ``label:``; it must not become one."""
        labels = [ln.label for ln in asmparse.parse(DIS, asmparse.SPARC)
                  if ln.kind is Kind.LABEL]
        assert not any(lab.startswith("0x") for lab in labels)


class TestDisBranchTargets:
    def test_bare_0x_target_gets_a_synthetic_label(self):
        lines = asmparse.parse(LOOP, asmparse.SPARC)
        labels = [ln.label for ln in lines if ln.kind is Kind.LABEL]
        assert ".L4" in labels or ".L00000004" in labels

    def test_branch_operand_resolves_to_that_label(self):
        lines = [ln for ln in asmparse.parse(LOOP, asmparse.SPARC)
                 if ln.kind is Kind.INSTR]
        branch = [ln for ln in lines if ln.mnemonic == "b"][0]
        assert compare._branch_target(branch, asmparse.SPARC) in (
            ".L4", ".L00000004")

    def test_loop_body_is_found(self):
        lines = asmparse.parse(LOOP, asmparse.SPARC)
        body = compare.loop_body_strict(lines, asmparse.SPARC)
        assert body is not None, "dis listing should yield a loop body"


class TestDisClassification:
    def test_fp_instructions_classified(self):
        """The real point: dis mnemonics must reach the classifier intact."""
        from f77port.opclass import classify
        fadds = [ln for ln in instrs(DIS) if ln.mnemonic == "fadds"][0]
        assert classify(asmparse.SPARC, fadds.mnemonic,
                        fadds.operands).value == "fadd"

    def test_listing_has_structure(self):
        lines = asmparse.parse(DIS, asmparse.SPARC)
        assert compare.histogram(lines, asmparse.SPARC).has_listing_structure

    def test_report_counts_the_float_op(self):
        lines = asmparse.parse(DIS, asmparse.SPARC)
        assert compare.histogram(lines, asmparse.SPARC).total_fp == 1


class TestObjdumpStillWorks:
    """The dis rule must not have displaced the existing objdump format."""

    OBJDUMP = """\
00000000 <saxpy_>:
   0:   9d e3 bf a0     save  %sp, -96, %sp
   4:   c2 00 00 00     ld    [%o0], %f0
   8:   81 c7 e0 08     ret
"""

    def test_bytes_and_mnemonic_separated(self):
        lines = [ln for ln in asmparse.parse(self.OBJDUMP, asmparse.SPARC)
                 if ln.kind is Kind.INSTR]
        assert lines[0].mnemonic == "save"
        assert lines[1].mnemonic == "ld"

    def test_dash_separated_64bit_bytes(self):
        text = ("0000000000000000 <f_>:\n"
                "   0:\t9d-e3-bf-a0\tsave\t%sp, -96, %sp\n")
        lines = [ln for ln in asmparse.parse(text, asmparse.SPARC)
                 if ln.kind is Kind.INSTR]
        assert lines[0].mnemonic == "save"

    @pytest.mark.parametrize("line,expect", [
        ("   0:\t9d e3 bf a0 \tsave\t%sp, -96, %sp\n", "save"),
        ("   0:\t9d-e3-bf-a0\trestore\n", "restore"),
    ])
    def test_byte_group_spellings(self, line, expect):
        lines = [ln for ln in asmparse.parse(line, asmparse.SPARC)
                 if ln.kind is Kind.INSTR]
        assert lines[0].mnemonic == expect

class TestDisEndToEnd:
    """The full analyze path on a dis listing, which is all the target produces.

    Solaris has no objdump, so every ``*.sparc.s`` in the feedback loop is dis
    output. If the parser cannot read that format the tool is useless on the
    only machine that can make the reference.
    """

    def test_fixture_parses_to_the_expected_classes(self, fixtures_dir):
        text = (fixtures_dir / "dis.sparc.s").read_text()
        h = compare.histogram(asmparse.parse(text, asmparse.SPARC),
                              asmparse.SPARC)
        assert h.total_fp == 2
        assert h.counts.get(__import__("f77port.opclass",
                                       fromlist=["OpClass"]).OpClass.FMUL) == 1

    def test_analyze_passes_against_the_matching_x86_listing(self, tmp_path,
                                                             fixtures_dir):
        d = tmp_path / "work"
        d.mkdir()
        (d / "s.sparc.s").write_text((fixtures_dir / "dis.sparc.s").read_text())
        (d / "s.x86.s").write_text((fixtures_dir / "sample.x86.s").read_text())
        from f77port import sets
        res = sets.analyze(d, "s", sun_flags=["-g", "-O"], write=False)
        assert res.verdict == "PASS", res.problems
        assert res.report.loop_trusted
        assert res.report.sparc_hist.total_fp == 2

    def test_analyze_cli_fingerprint_works_on_dis(self, tmp_path, run_cli,
                                                  fixtures_dir):
        d = tmp_path / "work"
        d.mkdir()
        (d / "t.sparc.s").write_text((fixtures_dir / "dis.sparc.s").read_text())
        (d / "t.x86.s").write_text((fixtures_dir / "sample.x86.s").read_text())
        code, out, err = run_cli(["analyze", str(d), "t", "--sun=-g -O",
                                  "--fingerprint"])
        assert code == 0, out + err
        assert out.strip().startswith("0")

    def test_dis_listing_is_not_reported_as_unparsed(self, fixtures_dir):
        text = (fixtures_dir / "dis.sparc.s").read_text()
        rep = compare.build_report(text, text)
        assert rep.empty_side == ""
        assert not rep.wrong_lang
        assert not rep.binary
        assert not rep.build_log
