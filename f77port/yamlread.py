"""Read back the YAML that :mod:`f77port.yamlout` writes.

This is not a general YAML parser and does not try to be. It reads the subset
the emitter produces -- block mappings, block sequences, plain and quoted
scalars, literal block scalars, and the empty ``[]``/``{}`` -- which is exactly
what a document written by this tool contains.

The reason it exists at all: ``f77port trace --graph callgraph.yaml`` has to
load a graph that was written earlier, and PyYAML is not available (the tool
installs with no third-party packages). Writing a reader for our own output is
a few dozen lines; depending on a parser would break the target machine.

Anything outside the subset raises :class:`YamlError` rather than guessing. A
silently misread document would send the reader to the wrong file, which is the
failure this whole feature exists to prevent.
"""

from __future__ import annotations

import re

#: A key at the start of a line: bare, or double-quoted.
_KEY = re.compile(r'^(?:"((?:[^"\\]|\\.)*)"|([^:\s][^:]*?))\s*:(?:\s+(.*))?$')

#: Block scalar headers.
_BLOCK = re.compile(r"^([|>])([+-]?)$")

_ESCAPE = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "0": "\0"}


class YamlError(RuntimeError):
    """The document is not in the subset this reader understands."""


class _Line:
    """One physical line, with its indentation and whether it is blank."""

    __slots__ = ("indent", "text", "blank", "raw")

    def __init__(self, raw: str) -> None:
        self.raw = raw
        stripped = raw.lstrip(" ")
        self.indent = len(raw) - len(stripped)
        self.text = stripped.rstrip()
        self.blank = not self.text

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Line {self.indent} {self.text!r}>"


def _lines(text: str) -> list[_Line]:
    """Split into lines, dropping comments and document markers.

    Blank lines are kept: a literal block scalar may contain them, and dropping
    them would silently change the string.
    """
    out: list[_Line] = []
    for raw in text.splitlines():
        if raw.strip() in ("---", "..."):
            continue
        if raw.lstrip().startswith("#"):
            continue
        out.append(_Line(raw))
    return out


def _unquote(s: str) -> str:
    """Turn a double-quoted scalar body into the string it represents."""
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == "x" and i + 3 < len(s):
                out.append(chr(int(s[i + 2:i + 4], 16)))
                i += 4
                continue
            out.append(_ESCAPE.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _scalar(text: str) -> object:
    """Interpret one scalar token."""
    t = text.strip()
    if t == "":
        return None
    if t == "[]":
        return []
    if t == "{}":
        return {}
    if t.startswith('"') and t.endswith('"') and len(t) >= 2:
        return _unquote(t[1:-1])
    if t.startswith("'") and t.endswith("'") and len(t) >= 2:
        return t[1:-1].replace("''", "'")
    low = t.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if low in (".nan",):
        return float("nan")
    if low in (".inf", "+.inf"):
        return float("inf")
    if low == "-.inf":
        return float("-inf")
    # Only unquoted tokens reach here, and the emitter quotes anything that
    # looks like a number but is a string, so a numeric parse is safe.
    if re.fullmatch(r"[+-]?\d+", t):
        return int(t)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", t):
        return float(t)
    return t


def _split_key(text: str) -> tuple[str, str] | None:
    """Split ``key: rest`` into its parts, or None if this is not a key line."""
    m = _KEY.match(text)
    if not m:
        return None
    if m.group(1) is not None:
        key = _unquote(m.group(1))
    else:
        key = m.group(2).strip()
    return key, (m.group(3) or "")


def _block_scalar(lines: list[_Line], i: int, parent_indent: int,
                  header: str) -> tuple[str, int]:
    """Collect a literal block scalar's lines and return (value, next index)."""
    collected: list[_Line] = []
    while i < len(lines):
        ln = lines[i]
        if ln.blank:
            collected.append(ln)
            i += 1
            continue
        if ln.indent <= parent_indent:
            break
        collected.append(ln)
        i += 1

    # Trailing blank lines belong to the document, not the scalar.
    while collected and collected[-1].blank:
        collected.pop()

    content_indent = min((ln.indent for ln in collected if not ln.blank),
                         default=parent_indent + 2)
    body = []
    for ln in collected:
        if ln.blank:
            body.append("")
        else:
            body.append(ln.raw[content_indent:])

    text = "\n".join(body)
    if header.startswith("|"):
        # "|" keeps the final newline, "|-" strips it.
        if not header.endswith("-"):
            text += "\n"
    else:  # folded ">"
        text = " ".join(part for part in body if part)
        if not header.endswith("-"):
            text += "\n"
    return text, i


def _parse_block(lines: list[_Line], i: int, indent: int) -> tuple[object, int]:
    """Parse a mapping or sequence starting at *i* with the given *indent*."""
    if i >= len(lines):
        return None, i
    if lines[i].text.startswith("- "):
        return _parse_sequence(lines, i, indent)
    if lines[i].text == "-":
        return _parse_sequence(lines, i, indent)
    return _parse_mapping(lines, i, indent)


def _parse_sequence(lines: list[_Line], i: int,
                    indent: int) -> tuple[list, int]:
    items: list = []
    while i < len(lines):
        ln = lines[i]
        if ln.blank:
            i += 1
            continue
        if ln.indent != indent or not (ln.text == "-"
                                       or ln.text.startswith("- ")):
            break
        rest = ln.text[1:].lstrip()
        if rest == "":
            i += 1
            if i < len(lines) and not lines[i].blank and lines[i].indent > indent:
                value, i = _parse_block(lines, i, lines[i].indent)
            else:
                value = None
            items.append(value)
            continue

        # "- |" is a literal block scalar as a sequence item. It has to be
        # handled before the key split, because "|" is not a key.
        block = _BLOCK.match(rest)
        if block:
            i += 1
            value, i = _block_scalar(lines, i, indent,
                                     block.group(1) + block.group(2))
            items.append(value)
            continue

        # "- - 1" is a sequence nested directly inside a sequence item. The
        # inner dash sits at indent + 2, so the rest of the item is parsed as a
        # block at that indent, with the current line rewritten to match.
        if rest == "-" or rest.startswith("- "):
            sub = [_Line(" " * (indent + 2) + rest)]
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt.blank:
                    sub.append(nxt)
                    i += 1
                    continue
                if nxt.indent <= indent:
                    break
                sub.append(nxt)
                i += 1
            value, _ = _parse_sequence(sub, 0, indent + 2)
            items.append(value)
            continue

        split = _split_key(rest)
        if split is not None:
            # "- key: value" starts a mapping whose keys sit at indent + 2.
            sub = [_Line(" " * (indent + 2) + rest)]
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt.blank:
                    sub.append(nxt)
                    i += 1
                    continue
                if nxt.indent <= indent:
                    break
                sub.append(nxt)
                i += 1
            value, _ = _parse_mapping(sub, 0, indent + 2)
            items.append(value)
            continue

        items.append(_scalar(rest))
        i += 1
    return items, i


def _parse_mapping(lines: list[_Line], i: int,
                   indent: int) -> tuple[dict, int]:
    out: dict = {}
    while i < len(lines):
        ln = lines[i]
        if ln.blank:
            i += 1
            continue
        if ln.indent != indent:
            break
        if ln.text == "-" or ln.text.startswith("- "):
            break
        split = _split_key(ln.text)
        if split is None:
            raise YamlError(f"cannot read line: {ln.raw!r}")
        key, rest = split

        block = _BLOCK.match(rest.strip())
        if block:
            i += 1
            value, i = _block_scalar(lines, i, indent, block.group(1)
                                     + block.group(2))
            out[key] = value
            continue

        if rest.strip() == "":
            i += 1
            # A nested block is whatever follows at a deeper indent.
            j = i
            while j < len(lines) and lines[j].blank:
                j += 1
            if j < len(lines) and lines[j].indent > indent:
                value, i = _parse_block(lines, j, lines[j].indent)
            else:
                value = None
            out[key] = value
            continue

        out[key] = _scalar(rest)
        i += 1
    return out, i


def load(text: str) -> object:
    """Parse a document written by :func:`f77port.yamlout.dump`."""
    lines = _lines(text)
    i = 0
    while i < len(lines) and lines[i].blank:
        i += 1
    if i >= len(lines):
        return None
    # A document may be a bare scalar or an empty container, not only a
    # mapping or a sequence. ``dump("hello")`` writes ``hello`` and
    # ``dump([])`` writes ``[]``; treating every root as a block raised
    # "cannot read line" on both.
    first = lines[i]
    if len(lines) - i == 1 and not (first.text == "-"
                                    or first.text.startswith("- ")):
        if _split_key(first.text) is None:
            return _scalar(first.text)
    value, _ = _parse_block(lines, i, first.indent)
    return value
