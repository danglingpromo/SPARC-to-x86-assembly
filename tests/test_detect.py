"""Content-based classification: what is this file, really?

The filename is a convention, not a guarantee. A wrapper can capture a build
log under ``.s``, an ELF object can be renamed, and a Fortran source can be
supplied where a listing was expected. Each of those produces a confident
report about the wrong file unless the content is checked first.
"""

from __future__ import annotations

import pytest

from f77port import asmparse, detect


def lines(text: str, dialect=asmparse.SPARC):
    return asmparse.parse(text, dialect)


class TestLooksLikeBinary:
    def test_an_elf_magic_is_binary(self):
        assert detect.looks_like_binary([], "\x7fELF\x02\x01\x01")

    def test_plain_text_is_not_binary(self):
        assert not detect.looks_like_binary([], "\tnop\n\tret\n")

    def test_empty_text_is_not_binary(self):
        assert not detect.looks_like_binary([], "")

    def test_a_few_control_characters_are_tolerated(self):
        # One control character in a long line is under the 10% threshold.
        assert not detect.looks_like_binary([], "\tnop\n" * 100 + "\x01\n")

    def test_mostly_control_characters_is_binary(self):
        assert detect.looks_like_binary([], "\x01\x02\x03\x04" * 100)


class TestLooksLikeBuildLog:
    @pytest.mark.parametrize("first,second", [
        ("f77 -O -c foo.f", "f77 -O -c bar.f"),
        ("gfortran -O2 -c foo.f", "gfortran -O2 -c bar.f"),
        ("compiling foo.f", "compiling bar.f"),
        ("foo_rc=0", "bar_rc=0"),
        ("warning: something", "warning: else"),
        ("error: something", "error: else"),
        ("note: something", "note: else"),
        ("command line: f77", "command line: gcc"),
        ("exit code 1", "exit code 2"),
        ("returncode=2", "returncode=3"),
    ])
    def test_a_build_log_is_recognised(self, first, second):
        # Two marker lines: one alone is not decisive, because a listing may
        # legitimately mention a warning once.
        assert detect.looks_like_build_log(lines(first + "\n" + second + "\n"))

    def test_one_marker_line_is_not_enough(self):
        assert not detect.looks_like_build_log(lines("warning: something\n"))

    def test_a_real_listing_is_not_a_build_log(self):
        text = "\tsave %sp, -96, %sp\n\tfadds %f0, %f2, %f4\n\tret\n"
        assert not detect.looks_like_build_log(lines(text))

    def test_a_marker_inside_a_symbol_is_not_a_log(self):
        """A warning quoted in a symbol name must not make a listing look
        like a log."""
        text = "\tcall warning_handler\n\tret\n"
        assert not detect.looks_like_build_log(lines(text))


class TestLooksLikeFortran:
    def test_a_real_source_is_recognised(self):
        text = ("      SUBROUTINE FOO(N)\n      INTEGER N\n"
                "      RETURN\n      END\n")
        assert detect.looks_like_fortran(lines(text))

    def test_a_listing_is_not_fortran(self):
        text = "\tsave %sp, -96, %sp\n\tfadds %f0, %f2, %f4\n\tret\n"
        assert not detect.looks_like_fortran(lines(text))

    def test_a_comment_mentioning_return_is_not_fortran(self):
        text = "c     this routine will return\nc     subroutine foo\n"
        assert not detect.looks_like_fortran(lines(text))

    def test_a_two_word_declaration_counts(self):
        """INTEGER N and RETURN are two words and are normal Fortran. An
        earlier version required five, and reported real source as unknown."""
        text = "      INTEGER N\n      RETURN\n      END\n"
        assert detect.looks_like_fortran(lines(text))

    def test_a_declaration_with_a_parenthesis_counts(self):
        text = "      REAL X(10)\n      RETURN\n      END\n"
        assert detect.looks_like_fortran(lines(text))

    def test_an_empty_file_is_not_fortran(self):
        assert not detect.looks_like_fortran([])


class TestFirstToken:
    def test_the_first_instruction_wins(self):
        text = "\tsave %sp, -96, %sp\n\tret\n"
        assert detect.first_token(lines(text)) == "save"

    def test_a_comment_is_skipped(self):
        text = "! a comment\n\tnop\n"
        assert detect.first_token(lines(text)) == "nop"

    def test_a_directive_is_skipped(self):
        text = "\t.file \"x.f\"\n\tnop\n"
        assert detect.first_token(lines(text)) == "nop"

    def test_a_pseudo_mnemonic_from_the_wrong_dialect_is_skipped(self):
        """Parse an x86 listing as SPARC and '#' becomes a mnemonic. Reporting
        'first=#' tells the reader nothing; 'pushq' does."""
        text = "# a comment\npushq %rbp\n"
        assert detect.first_token(lines(text, asmparse.X86)) == "pushq"

    def test_a_label_is_used_when_no_instruction_parses(self):
        """A file with only a label and directives has no instruction to
        report, so the raw line is the best answer available."""
        text = "foo:\n\t.file \"x.f\"\n"
        assert detect.first_token(lines(text)) == "foo:"

    def test_a_directive_only_file_is_a_dash(self):
        text = "\t.file \"x.f\"\n\t.section \".text\"\n"
        assert detect.first_token(lines(text)) == "-"

    def test_a_blank_raw_line_is_skipped(self):
        text = "\n\nfoo:\n"
        assert detect.first_token(lines(text)) == "foo:"

    def test_an_instruction_with_no_mnemonic_is_skipped(self):
        """A malformed line can parse as an instruction with nothing in it.
        Reporting an empty token would tell the reader nothing."""
        from f77port.asmparse import Kind, Line
        ls = [Line(raw="", kind=Kind.INSTR, mnemonic=""),
              Line(raw="\tnop", kind=Kind.INSTR, mnemonic="nop")]
        assert detect.first_token(ls) == "nop"

    def test_an_empty_listing_is_a_dash(self):
        assert detect.first_token([]) == "-"

    def test_a_blank_line_is_skipped(self):
        text = "\n\n\tnop\n"
        assert detect.first_token(lines(text)) == "nop"

    def test_a_token_is_capped_at_twenty_four_characters(self):
        text = "a" * 40 + "\n"
        assert len(detect.first_token(lines(text))) == 24

    def test_a_token_with_no_letters_is_skipped(self):
        text = "12345\n\tnop\n"
        assert detect.first_token(lines(text)) == "nop"


class TestCountRegisters:
    def test_a_sparc_listing_counts_its_registers(self):
        text = "\tsave %sp, -96, %sp\n\tfadds %f0, %f2, %f4\n\tret\n"
        sparc, x86 = detect.count_registers(lines(text))
        assert sparc > 0

    def test_an_x86_listing_counts_its_registers(self):
        text = "pushq %rbp\nmovq %rsp, %rbp\nret\n"
        sparc, x86 = detect.count_registers(lines(text, asmparse.X86))
        assert x86 > 0

    def test_an_empty_listing_counts_nothing(self):
        assert detect.count_registers([]) == (0, 0)
