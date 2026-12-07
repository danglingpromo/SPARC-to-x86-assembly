"""Content-based classification of assembly listings.

The filename a listing carries is a convention, not a guarantee: on the target
machine the SPARC reference is often sitting under the name the compiler chose,
or a wrapper captured a build log under the expected name, or an ELF object was
renamed to ``.s``. Every one of those produces a confident report about the
wrong file unless the content is checked first.

These predicates answer "what is this file, really?" and are shared by the
comparison report, the set pipeline and the ``dialect`` command. They live here
rather than inside ``compare`` because three modules need them and none of them
should reach into another's privates.
"""

from __future__ import annotations

import re

from . import asmparse
from .asmparse import Kind, Line


def looks_like_binary(lines: list[Line], text: str) -> bool:
    """True if the input is an object file or something else non-textual.

    'f77 -- -S' writes text. An ELF object renamed to .s is the classic
    missupply: it has no mnemonics at all, so every instruction lands in OTHER
    and the report reads as a computation mismatch.
    """
    if text.startswith("\x7fELF"):
        return True
    # Non-printable content anywhere in the first few KB is decisive enough.
    sample = text[:4096]
    if not sample:
        return False
    nontext = sum(1 for ch in sample
                  if ch not in "\t\n\r" and (ord(ch) < 32 or ord(ch) == 127))
    return nontext > len(sample) * 0.10


def looks_like_build_log(lines: list[Line]) -> bool:
    """True if the text reads as a compiler/build log rather than a listing.

    This happens easily: a wrapper script writes ``f77 ... -S > out.s`` and the
    shell captures the command echo, warnings and an ``rc=`` line into the same
    file. The result has no instructions at all, so it parses to nothing and the
    tool reports the file as unparsed without saying why.
    """
    markers = ("_rc=", "returncode", "rc=", "warning:", "error:", "note:",
               "command line", "compiling", "f77 ", "gfortran ", "gcc ",
               "compilation", "exit code")
    hits = 0
    for ln in lines:
        raw = ln.raw.strip()
        if not raw:
            continue
        low = raw.lower()
        for m in markers:
            # Only match at the start of a line: a warning quoted inside a
            # symbol name or string literal must not make a listing look like a
            # log.
            if low.startswith(m):
                hits += 1
                break
        else:
            # Wrapper scripts name their status fields variously:
            # sparc_compile_rc=0, x86_rc=0, rc=0 ...
            if re.match(r"^[a-z_][a-z0-9_]*_?(rc|status|result)=", low):
                hits += 1
        if hits >= 2:
            return True
    return False


#: Type words that begin a Fortran declaration. Used with a following name to
#: recognise a declaration line, which is what a real source file is full of.
_FORTRAN_TYPE_WORDS = frozenset({
    "integer", "real", "double", "complex", "logical", "character", "byte",
    "dimension", "common", "parameter", "external", "intrinsic", "save",
    "data", "implicit", "allocatable", "pointer", "target", "intent",
})

#: Tokens that only appear in Fortran source, never in an assembly listing.
#: Used to tell "wrong file supplied" apart from "files genuinely differ".
_FORTRAN_MARKERS = (
    "program", "subroutine", "function", "implicit", "integer", "real",
    "double", "complex", "logical", "character", "dimension", "common",
    "parameter", "write", "read", "format", "continue", "return", "enddo",
    "endif", "call", "allocate", "data", "external", "intrinsic", "save",
)


def looks_like_fortran(lines: list[Line]) -> bool:
    """True if the text reads as Fortran source rather than an assembly listing.

    Two independent markers are required, because either alone is weak:

    * a statement keyword in the first position (``SUBROUTINE``, ``INTEGER``,
      ``DIMENSION`` ...). An assembler mnemonic is never one of these.
    * a declaration-shaped line: a type word followed by a name, or a
      parenthesised argument list. This is what separates real source from a
      file that merely mentions ``return`` in a comment.

    An earlier version also required lines of five or more words. That was
    wrong: ``INTEGER N`` and ``RETURN`` are two words and are perfectly normal
    Fortran, so a genuine source file was reported as "unknown dialect".
    """
    hits = 0
    shaped = 0
    for ln in lines:
        raw = ln.raw.strip().lower()
        if not raw or raw[0] in "c*!#":
            continue
        words = raw.split()
        head = words[0].rstrip("(:,")
        if head in _FORTRAN_MARKERS:
            hits += 1
        # A declaration or a call: "integer n", "real*8 x(10)", "call foo(a)".
        if len(words) >= 2 and (head in _FORTRAN_TYPE_WORDS
                                or "(" in raw):
            shaped += 1
        if hits >= 2 and shaped >= 1:
            return True
    return False


def first_token(lines: list[Line]) -> str:
    """First meaningful token in a listing, for diagnosing a wrong file.

    Skips anything that is not real content: comments, assembler directives, and
    junk that the wrong dialect's tokenizer turns into a pseudo-mnemonic. That
    last case matters: parse an x86 listing as SPARC and '#' becomes a mnemonic,
    so naive extraction reports 'first=#' and tells the reader nothing. Getting
    'pushq' instead is what makes the diagnosis obvious.
    """
    def meaningful(tok: str) -> bool:
        if not tok:
            return False
        if tok[0] in "#!;@*" or tok.startswith((".", "/*")):
            return False
        return any(c.isalpha() for c in tok)

    for ln in lines:
        if ln.kind is Kind.INSTR and meaningful(ln.mnemonic or ""):
            return ln.mnemonic[:24]
    for ln in lines:
        raw = ln.raw.strip()
        if not raw:
            continue
        head = raw.split()[0]
        if meaningful(head):
            return head[:24]
    return "-"


def count_registers(lines: list[Line]) -> tuple[int, int]:
    """Count SPARC-style and x86-style register operands.

    Registers decide the dialect, not mnemonics: the classifier's SPARC table
    only names the operations it cares about, so most SPARC mnemonics fall
    through to INT and an x86 listing "parses" as SPARC without complaint.
    %g/%o/%l/%i/%f and %sp/%fp cannot be confused with
    %r*/%e*/%xmm/%ymm/%st.
    """
    sparc_regs = x86_regs = 0
    for ln in lines:
        if ln.kind is not Kind.INSTR:
            continue
        for op in ln.operands:
            tok = op.strip().lower()
            if not tok.startswith("%"):
                continue
            if tok.startswith(("%g", "%o", "%l", "%i", "%f", "%sp", "%fp")):
                sparc_regs += 1
            elif tok.startswith(("%r", "%e", "%xmm", "%ymm", "%zmm", "%st")):
                x86_regs += 1
    return sparc_regs, x86_regs


def dialect_of(lines: list[Line]) -> str:
    """Guess the dialect of a listing from its register names.

    Returns ``"sparc"``, ``"x86"`` or ``""`` when neither side has any
    registers, which is the honest answer for a build log or a truncated file.
    """
    sparc_regs, x86_regs = count_registers(lines)
    if not sparc_regs and not x86_regs:
        return ""
    return "sparc" if sparc_regs > x86_regs else "x86"
