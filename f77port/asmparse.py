"""Dialect-tolerant assembly text parser for SPARC (Sun as) and x86-64 (GNU as AT&T).

Produces a list of :class:`Line` objects.  The parser is intentionally forgiving:
it preserves the original text so a normalizer can re-emit a file with only the
lines it understands rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re

SPARC = "sparc"
X86 = "x86"

#: SPARC register names (windowed int + float + special).
_SPARC_REG = re.compile(
    r"%(?:[goli][0-7]|fp|sp|o7|g0|pc|npc|y|f(?:[0-9]|[1-5][0-9]|6[0-2])|"
    r"f(?:s|d)[0-9]+|fsr|icc|fcc[0-3]|tick|asi|pstate|tpc|tnpc)", re.I)

_LABEL_RE = re.compile(r"^\s*([.$\w][\w.$]*)\s*:\s*(.*)$")

#: Solaris ``dis`` output line.
#:
#: Solaris has no objdump; the standard disassembler is ``dis``, which prints::
#:
#:     0x00000000:       9de3bfa0   save       %sp, -96, %sp
#:
#: The address carries an ``0x`` prefix and the instruction word is a single
#: packed hex value rather than space-separated bytes. Without this rule the
#: hex word is taken for the mnemonic, so every instruction classifies as OTHER
#: and a perfectly good Solaris disassembly reports as "unparsed" -- the same
#: class of failure the objdump rule exists to prevent.
_DIS = re.compile(
    r"^\s*0x([0-9a-fA-F]+):\s+"       # 0x-prefixed address
    r"(?:[0-9a-fA-F]{8}\s+)?"         # packed instruction word
    r"(?P<mnemonic>[A-Za-z][A-Za-z0-9_.]*)"
    r"[\s]*(?P<operands>.*)$"
)


class Kind(Enum):
    BLANK = "blank"
    COMMENT = "comment"
    DIRECTIVE = "directive"
    LABEL = "label"
    INSTR = "instr"


@dataclass
class Line:
    """One parsed assembly line."""

    raw: str
    kind: Kind
    label: str = ""
    mnemonic: str = ""
    operands: list[str] = None  # type: ignore[assignment]
    lineno: int = 0

    def __post_init__(self) -> None:
        if self.operands is None:
            self.operands = []

    @property
    def text(self) -> str:
        """Canonical ``mnemonic operands`` text (no label)."""
        if not self.mnemonic:
            return ""
        if self.operands:
            return f"{self.mnemonic} {', '.join(self.operands)}"
        return self.mnemonic

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Line({self.lineno}, {self.kind.value}, {self.text!r})"


def _split_operands(s: str) -> list[str]:
    """Split an AT&T / SPARC operand list on top-level commas."""
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        out.append(tail)
    return [o for o in out if o]


def _synth_objdump_labels(lines: list["Line"]) -> list["Line"]:
    """Give objdump branch targets a label so loops can be found.

    objdump prints ``bne %icc, 3c <saxpy_+0x3c>`` and never emits a line
    labelled ``3c``. Every loop detector in compare.py works by matching a
    branch target to a label, so without this the listing appears to contain no
    loops at all -- a real disassembly of a real SAXPY loop reported
    "loop bodies: 0". Synthetic ``.L3c`` labels restore the structure without
    altering any instruction.
    """
    if not any(ln.kind is Kind.INSTR for ln in lines):
        return lines
    targets: set[str] = set()
    for ln in lines:
        if ln.kind is not Kind.INSTR:
            continue
        for op in ln.operands:
            m = re.match(r"^([0-9a-fA-F]+)\s+<", op.strip())
            if m:
                targets.add(m.group(1).lower())
                continue
            # dis prints a bare 0x-prefixed target: "ba 0x0000001c".
            m = re.match(r"^0x([0-9a-fA-F]+)$", op.strip())
            if m:
                targets.add(m.group(1).lower())
    if not targets:
        return lines
    out: list[Line] = []
    for ln in lines:
        if ln.kind is Kind.INSTR:
            m = re.search(r"^\s*(?:0x)?([0-9a-fA-F]+):", ln.raw)
            if m and m.group(1).lower() in targets:
                name = f".L{m.group(1).lower()}"
                out.append(Line(name + ":", Kind.LABEL, label=name,
                                lineno=ln.lineno))
        out.append(ln)
    return out


def parse(text: str, dialect: str) -> list[Line]:
    """Parse assembly ``text`` for the given ``dialect`` (SPARC or X86)."""
    if dialect not in (SPARC, X86):
        raise ValueError(f"unknown dialect {dialect!r}")
    lines: list[Line] = []
    for i, raw in enumerate(text.splitlines(), start=1):
        lines.append(_parse_line(raw, dialect, i))
    return _synth_objdump_labels(lines)


def _parse_line(raw: str, dialect: str, lineno: int) -> Line:
    stripped = raw.strip()

    if not stripped:
        return Line(raw, Kind.BLANK, lineno=lineno)

    # Comments: SPARC uses '!', x86 uses '#'.
    if stripped.startswith("!") or (dialect == X86 and stripped.startswith("#")):
        return Line(raw, Kind.COMMENT, lineno=lineno)

    # objdump -d emits a short header before the first function. Those lines look
    # like instructions to a naive tokeniser ("file format elf32-sparc",
    # "Disassembly of section .text:") and inflate the instruction count. Skip
    # them: they appear only before the first address-labelled line.
    if re.match(r"^\S+:\s+file format ", stripped) or \
            stripped.lower().startswith("disassembly of section"):
        return Line(raw, Kind.DIRECTIVE, mnemonic=stripped, lineno=lineno)

    # objdump -d function label:  "00000000 <saxpy_>:". Without this the line
    # parses as an instruction and the listing has no labels at all, so every
    # loop detector and the has_listing_structure check fail even though the
    # disassembly is perfectly good.
    m_fn = _OBJDUMP_LABEL.match(stripped)
    if m_fn:
        return Line(raw, Kind.LABEL, label=m_fn.group(1), lineno=lineno)

    # dis / objdump disassembly, checked before the label rule because "0:"
    # looks exactly like a numeric label. Without this the address became the
    # label and the first instruction byte became the mnemonic.
    if _DIS.match(raw) or _OBJDUMP.match(raw):
        ln = _parse_instr(stripped, dialect, lineno)
        ln.raw = raw
        return ln

    # Labels may start with '.' (e.g. ".LL2:") -- check before directives.
    m_label = _LABEL_RE.match(raw)
    if m_label and not m_label.group(1).lower() in (
            "section", "text", "data", "bss", "globl", "global", "type", "size",
            "align", "p2align", "ascii", "asciz", "string", "byte", "word",
            "long", "quad", "zero", "comm", "local", "file", "ident", "cfi_startproc"):
        label, rest = m_label.group(1), m_label.group(2).strip()
        if not rest:
            return Line(raw, Kind.LABEL, label=label, lineno=lineno)
        ln = _parse_instr(rest, dialect, lineno)
        ln.raw, ln.label = raw, label
        return ln

    # Directives / sections.
    if stripped.startswith("."):
        return Line(raw, Kind.DIRECTIVE, mnemonic=stripped, lineno=lineno)

    # Strip trailing comment for instruction parsing.
    body = stripped
    if dialect == SPARC and "!" in body:
        body = body.split("!", 1)[0].strip()
    if dialect == X86 and "#" in body:
        body = body.split("#", 1)[0].strip()
    # Tolerate '@' comments (ARM/other syntaxes leaking in).
    if "@" in body and not body.lstrip().startswith("."):
        cand = body.split("@", 1)[0].strip()
        # only treat as a comment if the '@' is not part of an operand/symbol
        if cand and ("@" not in cand):
            body = cand

    # A label was already handled above, before the directive check. This
    # second match is not dead: the '@' comment strip above can leave a body
    # that starts with a label, and the label must be split off before the
    # instruction is parsed or "foo@PLT" loses its suffix.
    m = _LABEL_RE.match(body)
    label = ""
    if m:
        label, body = m.group(1), m.group(2).strip()
        if not body:
            return Line(raw, Kind.LABEL, label=label, lineno=lineno)

    ln = _parse_instr(body, dialect, lineno)
    ln.raw = raw
    if label:
        ln.label = label
    return ln

#: objdump -d disassembly line:  "  1c:  9d e3 bf a0     save  %sp, -0x60, %sp"
#: The address and the raw instruction bytes come before the mnemonic. Without
#: stripping them the parser takes the first hex byte as the opcode, so the
#: listing appears to contain no recognisable instruction at all -- a disassembly
#: reported sp=0 and read as "the SPARC file is a log".
_OBJDUMP = re.compile(
    r"^\s*[0-9a-fA-F]+:\s+"
    # instruction bytes, either "9d e3 bf a0" or the 64-bit "9d-e3-bf-a0"
    r"(?:(?:[0-9a-fA-F]{2}[ -]){1,8}[0-9a-fA-F]{2}\s+)?"
    r"([A-Za-z][A-Za-z0-9_.]*)"        # mnemonic
    r"[\s]*(.*)$"                      # operands
)

#: objdump function label:  "00000000 <saxpy_>:"
_OBJDUMP_LABEL = re.compile(r"^[0-9a-fA-F]+\s+<([^>]+)>:\s*$")


def _parse_instr(body: str, dialect: str, lineno: int) -> Line:
    # Both disassembler formats are tried here too: this function is the one
    # that actually tokenises, so a caller that has already detected a
    # disassembly line still lands here. Matching only _OBJDUMP meant the dis
    # form fell through to the naive split and the address became the mnemonic.
    #
    # The two patterns put the mnemonic in different groups (dis has no byte
    # group), so each is read by name rather than by index -- a shared index is
    # exactly how the wrong token became the mnemonic in the first place.
    m = _DIS.match(body)
    if m:
        mnemonic, rest = m.group("mnemonic"), m.group("operands")
        return Line(body, Kind.INSTR, mnemonic=mnemonic.lower(),
                    operands=_split_operands(rest), lineno=lineno)
    m = _OBJDUMP.match(body)
    if m:
        mnemonic, rest = m.group(1), m.group(2)
        return Line(body, Kind.INSTR, mnemonic=mnemonic.lower(),
                    operands=_split_operands(rest), lineno=lineno)
    parts = body.split(None, 1)
    mnemonic = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    operands = _split_operands(rest)
    return Line(body, Kind.INSTR, mnemonic=mnemonic.lower(), operands=operands,
                lineno=lineno)


def is_sparc_register(token: str) -> bool:
    return bool(_SPARC_REG.search(token))