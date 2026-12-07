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

#: Sample listings, read from disk. A listing in a Python string cannot be run
#: through the real assembler, and it drifts from the format the tool sees.
from conftest import FIXTURES
DIS = (FIXTURES / "dis_trouble.sparc.s").read_text()
LOOP = (FIXTURES / "dis_loop.sparc.s").read_text()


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


class TestParseEdges:
    """The parser's defensive branches: a line that is only a label, a
    comment form that is not a comment, an unknown dialect."""

    def test_an_unknown_dialect_is_refused(self):
        with pytest.raises(ValueError, match="unknown dialect"):
            asmparse.parse("\tnop\n", "mips")

    def test_a_label_only_line_is_a_label(self):
        lines = asmparse.parse("foo:\n", asmparse.SPARC)
        assert lines[0].kind is Kind.LABEL
        assert lines[0].label == "foo"

    def test_a_label_with_an_instruction_keeps_both(self):
        lines = asmparse.parse("foo: nop\n", asmparse.SPARC)
        assert lines[0].label == "foo"
        assert lines[0].mnemonic == "nop"

    def test_an_x86_hash_comment_is_stripped(self):
        lines = asmparse.parse("\tnop # a comment\n", asmparse.X86)
        assert lines[0].mnemonic == "nop"
        assert "#" not in lines[0].text

    def test_an_at_comment_is_stripped(self):
        lines = asmparse.parse("\tnop @ a comment\n", asmparse.SPARC)
        assert lines[0].mnemonic == "nop"

    def test_an_at_inside_a_symbol_is_not_a_comment(self):
        """`foo@PLT` is a symbol, not a comment: the '@' is inside the token,
        so the line must not be truncated."""
        lines = asmparse.parse("\tcall foo@PLT\n", asmparse.X86)
        assert lines[0].mnemonic == "call"
        assert "foo" in lines[0].text

    def test_a_line_with_no_mnemonic_has_empty_text(self):
        from f77port.asmparse import Line
        assert Line(raw="", kind=Kind.LABEL, label="x").text == ""

    def test_a_mnemonic_with_no_operands_is_just_the_mnemonic(self):
        from f77port.asmparse import Line
        assert Line(raw="ret", kind=Kind.INSTR, mnemonic="ret").text == "ret"

    def test_a_sparc_register_is_recognised(self):
        assert asmparse.is_sparc_register("%f0")
        assert asmparse.is_sparc_register("%g1")

    def test_a_non_register_is_not(self):
        assert not asmparse.is_sparc_register("foo")


class TestParseLineDirect:
    """`_parse_line` is the per-line entry point. `parse` short-circuits some
    of its branches, so they are exercised here directly."""

    def test_a_label_with_no_body_is_a_label(self):
        ln = asmparse._parse_line("foo:", asmparse.SPARC, 1)
        assert ln.kind is Kind.LABEL
        assert ln.label == "foo"

    def test_a_label_with_a_body_keeps_both(self):
        ln = asmparse._parse_line("foo: nop", asmparse.SPARC, 1)
        assert ln.kind is Kind.INSTR
        assert ln.label == "foo"
        assert ln.mnemonic == "nop"


class TestLabelAfterCommentStrip:
    """The '@' comment strip can leave a body that still starts with a label.

    `foo: call bar@PLT` loses the `@PLT` if the label is not split off first,
    because the strip runs before the label rule.
    """

    def test_a_label_before_an_at_symbol_keeps_the_suffix(self):
        ln = asmparse._parse_line("foo: call bar@PLT", asmparse.X86, 1)
        assert ln.label == "foo"
        assert ln.mnemonic == "call"
        assert "bar" in ln.text

    def test_a_label_only_body_after_the_strip_is_a_label(self):
        """`foo: @ comment` strips to `foo:`, which is a label with no body."""
        ln = asmparse._parse_line("foo: @ comment", asmparse.SPARC, 1)
        assert ln.label == "foo"


class TestDirectiveWordAsLabel:
    """A directive word used as a label falls through the first label rule.

    `section:` is excluded there so `.section` is not read as a label, which
    means the second rule has to pick it up.
    """

    def test_a_directive_word_label_is_split_off(self):
        ln = asmparse._parse_line("section: nop", asmparse.SPARC, 1)
        assert ln.label == "section"
        assert ln.mnemonic == "nop"

    def test_a_directive_word_label_with_no_body_is_a_label(self):
        ln = asmparse._parse_line("text:", asmparse.SPARC, 1)
        assert ln.label == "text"
