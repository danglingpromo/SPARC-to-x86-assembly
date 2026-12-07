"""A small YAML writer: block style, no dependencies.

PyYAML is not an option. The tool installs with no third-party packages so it
can run on a locked-down target, and ``test_packaging`` asserts that. Only the
subset the call-graph document needs is emitted -- mappings, sequences and
scalars -- in block style and in insertion order.

Block style is the point: the file is read by a person and by an AI, and a
flow-style one-liner (``{a: 1, b: [2, 3]}``) is neither diffable nor pleasant
to read. Insertion order is preserved because the caller builds the document in
a deliberate order (meta, then repos, then routines) and that order is the
documentation.

The emitter is deliberately conservative about quoting: a scalar that could be
read back as a number, a boolean or null is quoted, so ``"0123"`` stays a
string and ``"no"`` does not become ``False``.
"""

from __future__ import annotations

import math
import re

#: Words YAML 1.1 reads as booleans or null. A string equal to one of these
#: must be quoted or it comes back as the wrong type.
_RESERVED = frozenset({
    "true", "false", "yes", "no", "on", "off", "null", "none", "~", "y", "n",
})

#: A plain scalar may contain only these characters and must not start with an
#: indicator character. Anything else is quoted, which is always safe.
_PLAIN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./+@%()\[\]-]*$")

#: A string that looks like a number must be quoted to stay a string.
_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")

_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}


# ---------------------------------------------------------------------------
# Scalars
# ---------------------------------------------------------------------------


def _quote(s: str) -> str:
    """Double-quote *s*, escaping what YAML cannot carry literally."""
    out = []
    for ch in s:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ord(ch) < 32 or ord(ch) == 127:
            out.append("\\x%02x" % ord(ch))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _block_ok(s: str) -> bool:
    """True if *s* can be written as a literal block without losing meaning.

    A literal block cannot represent trailing spaces, control characters, or a
    first line that starts with a space (the indentation would be eaten). When
    any of those apply the caller falls back to quoting.
    """
    body = s[:-1] if s.endswith("\n") else s
    lines = body.split("\n")
    if any(ln != ln.rstrip() for ln in lines):
        return False
    # Newlines are the block's own structure, so they are not "control
    # characters" here; anything else below 0x20 is.
    if any(ord(c) < 32 and c not in "\n\t" for c in body):
        return False
    if lines and lines[0].startswith(" "):
        return False
    return True


def _is_block(v: object) -> bool:
    return isinstance(v, str) and "\n" in v and _block_ok(v)


def _block_header(s: str) -> str:
    # "|" keeps the final newline, "|-" strips it. Getting this wrong changes
    # the string, so it is derived from the value rather than guessed.
    return "|" if s.endswith("\n") else "|-"


def _block_body(s: str) -> list[str]:
    body = s[:-1] if s.endswith("\n") else s
    return body.split("\n")


def _string(s: str) -> str:
    if s == "":
        return '""'
    if "\n" in s:
        return _quote(s)  # only reached when _block_ok said no
    if _PLAIN.match(s) and s.lower() not in _RESERVED and not _NUMBER.match(s):
        return s
    return _quote(s)


def _scalar(value: object) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return ".nan"
        if math.isinf(value):
            return ".inf" if value > 0 else "-.inf"
        # repr() is the shortest string that round-trips, which is what a
        # reader wants and what a parser needs.
        return repr(value)
    return _string(str(value))


# ---------------------------------------------------------------------------
# Emitter
# ---------------------------------------------------------------------------


def _emit(value: object, indent: int, out: list[str]) -> None:
    pad = " " * indent

    if isinstance(value, dict):
        if not value:
            out.append(pad + "{}")
            return
        for k, v in value.items():
            key = _string(str(k))
            if _is_block(v):
                out.append(f"{pad}{key}: {_block_header(v)}")
                for ln in _block_body(v):
                    out.append((" " * (indent + 2) + ln) if ln else "")
            elif isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{key}:")
                _emit(v, indent + 2, out)
            elif isinstance(v, dict):
                out.append(f"{pad}{key}: {{}}")
            elif isinstance(v, list):
                out.append(f"{pad}{key}: []")
            else:
                out.append(f"{pad}{key}: {_scalar(v)}")
        return

    if isinstance(value, list):
        if not value:
            out.append(pad + "[]")
            return
        for item in value:
            if _is_block(item):
                out.append(f"{pad}- {_block_header(item)}")
                for ln in _block_body(item):
                    out.append((" " * (indent + 2) + ln) if ln else "")
            elif isinstance(item, (dict, list)) and item:
                # "- " then the nested block, indented to sit under the dash.
                sub: list[str] = []
                _emit(item, indent + 2, sub)
                out.append(f"{pad}- {sub[0][indent + 2:]}")
                out.extend(sub[1:])
            elif isinstance(item, dict):
                out.append(f"{pad}- {{}}")
            elif isinstance(item, list):
                out.append(f"{pad}- []")
            else:
                out.append(f"{pad}- {_scalar(item)}")
        return

    out.append(pad + _scalar(value))


def dump(obj: object) -> str:
    """Serialise *obj* to a YAML document ending in exactly one newline."""
    out: list[str] = []
    _emit(obj, 0, out)
    return "\n".join(out) + "\n"


def dump_all(docs: list[object]) -> str:
    """Serialise several documents, separated by ``---``."""
    parts = ["---\n" + dump(d) for d in docs]
    return "".join(parts)
