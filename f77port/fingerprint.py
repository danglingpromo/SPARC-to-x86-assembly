"""Compact, hand-typeable encoding of a comparison report.

The target machine is air-gapped from the development machine: assembly cannot
be copied back, but a short code can be typed. This module packs the facts that
drive a diagnosis into 30 characters and unpacks them again.

Why the layout carries present_sparc: an earlier version dropped it, on the
claim that it was derivable from only_in_sparc. That was wrong. only_in_sparc
is ``sa_keys - sb_keys``; the full ``sa_keys`` cannot be reconstructed from it
plus the two totals. Without present_sparc a code cannot say what the SPARC
build actually contains, which is the first thing needed to judge whether the
classifier understands it at all.

Why unroll is NOT stored: compare_ratios computes it as sparc_total /
x86_total, so both operands are already in the code. Storing a derived value
spent six bits on nothing.

Crockford base32 drops I, L, O and U, so the four characters most often
confused with 1, 1, 0 and V cannot appear. Lowercase is accepted on input and
normalised, and the dashes are cosmetic -- they group the code into quads for
reading aloud, and are stripped before decoding.

The encoding is lossy in the numbers (totals cap at 255, deviations quantise to
1/255) and lossless in the diagnosis. The diagnosis is what a reader acts on;
the exact totals are not.

Layout (25 bytes, big-endian), packed into 40 base32 chars with __no padding__:

    byte 0      verdict(2) empty_side(2) build_log(2) swapped(2)
    byte 1      wrong_lang(2) binary(2) no_compiler(1) no_fp(1)
                ratio_ok(1) leaks_clean(1) loop_trusted(1)
    byte 2      loop_ratio_ok(2) version(3) candidates(3)
    byte 3      worst_deviation (0..255)
    byte 4      sparc_total (capped 255)
    byte 5      x86_total   (capped 255)
    byte 6      worst_class (4 bits, 15 = none) | first_token (4 bits)
    byte 7      loop_deviation (0..255)
    bytes 8-9   classes only on the SPARC side
    bytes 10-11 classes only on the x86 side
    bytes 12-13 classes present on the SPARC side
    bytes 14-17 per-class counts, SPARC (COUNTED order)
    bytes 18-21 per-class counts, x86   (COUNTED order)
    bytes 22-23 classes present on the x86 side
    byte 24     checksum (sum of bytes 0-23, mod 256)

25 bytes is 200 bits and 40 characters is 200 bits, so there is __no padding__
and the code is ten whole quads -- no ragged one-character tail. Exactly three
characters more than the 23-byte layout, which bought the two bytes needed for
``present_x86``: the previous version stored which classes the SPARC side
contains but not which the x86 side does, so a code could not state what the
x86 build actually emitted. The asymmetry cost a round trip to explain.

Class bit positions come from CLASS_ORDER, which is frozen: a code typed today
still decodes after the enum gains members. Never reorder it; append only.
"""

from __future__ import annotations

import struct

VERSION = 4

#: Crockford base32: no I, L, O or U. Confusable characters are folded on input.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_DECODE = {c: i for i, c in enumerate(_ALPHABET)}
#: Input folding: the characters a human mistypes for a valid one.
_FOLD = {"I": "1", "L": "1", "O": "0", "U": "V"}

#: Canonical class order. Frozen. Append only.
CLASS_ORDER = (
    "FABS", "FADD", "FCOM", "FCVT", "FDIV", "FMUL", "FNEG", "FSQRT", "FSUB",
    "FMA", "PACKED", "TRANSC_INLINE", "X87",
)

#: The classes whose per-side counts are stored verbatim. These four cover the
#: overwhelming majority of real numeric code, and knowing "sparc fadd=18,
#: x86 fadd=18" is what turns "fadd share differs by 0.294" into a fact you can
#: check. Every other class is still carried as set membership.
COUNTED = ("FADD", "FMUL", "FSUB", "FCOM")

_VERDICT = {"unknown": 0, "PASS": 1, "FAIL": 2, "EMPTY": 3}
_VERDICT_R = {v: k for k, v in _VERDICT.items()}
_SIDE = {"": 0, "sparc": 1, "x86": 2, "both": 3}
_SIDE_R = {v: k for k, v in _SIDE.items()}
_SWAPPED = {"": 0, "sparc-is-x86": 1, "x86-is-sparc": 2}
_SWAPPED_R = {v: k for k, v in _SWAPPED.items()}
_LOOP = {None: 0, True: 1, False: 2}
_LOOP_R = {v: k for k, v in _LOOP.items()}

_STRUCT = struct.Struct(">BBBBBBBBHHHHBBBBBBBBB")
_NBYTES = _STRUCT.size          # 25
_NCHARS = 40                    # 25 * 8 / 5 = 40 exactly; no padding
_PAD = _NCHARS * 5 - _NBYTES * 8    # 0

#: Sentinel for "no class diverged" in the 4-bit worst_class field.
_NO_CLASS = 15

#: First token of the side that failed to parse, bucketed. Knowing *what* the
#: bad file starts with distinguishes the failure modes that look identical in
#: the flag bits -- a build log ("compiling", "f77", "rc=") and a Fortran
#: source ("subroutine") both report build_log or wrong_lang, and a truncated
#: listing reports empty with no clue why.
_TOKEN = {
    "": 0, "-": 0,
    "compiling": 1, "f77": 1, "gfortran": 1, "gcc": 1, "rc=": 1,
    "subroutine": 2, "program": 2, "function": 2, "module": 2,
    "block": 2, "real": 2, "dimension": 2, "implicit": 2,
    ".file": 3, ".text": 3, ".section": 3, ".globl": 3,
    "!": 4, "#": 4, "c": 4, "\\x7fELF": 5, "elf": 5,
}
_TOKEN_R = {0: "", 1: "build-cmd", 2: "fortran", 3: "asm", 4: "prose",
            5: "binary"}


def _mask(names) -> int:
    """Bitmask of class names.

    Accepts either spelling. ``RatioComparison.sparc`` is keyed by the lowercase
    enum *value* ("fcom"), while ``only_in_sparc`` and CLASS_ORDER use the
    uppercase enum *name* ("FCOM"). Comparing them directly silently produced a
    zero mask, so the field looked empty rather than wrong -- the same
    case-mismatch that made _worst_class always report none.
    """
    m = 0
    for n in names or ():
        key = str(n).upper()
        if key in CLASS_ORDER:
            m |= 1 << CLASS_ORDER.index(key)
    return m


def _unmask(m: int) -> list[str]:
    return [n for i, n in enumerate(CLASS_ORDER) if m & (1 << i)]


def _cap(n) -> int:
    try:
        return max(0, min(255, int(n)))
    except (TypeError, ValueError):
        return 0


def _verdict_of(rep) -> str:
    if rep is None:
        return "unknown"
    if getattr(rep, "empty", False):
        return "EMPTY"
    # Report.ok is the one definition of success; it already accounts for a
    # trusted loop-body check that failed under a passing whole-file ratio.
    return "PASS" if getattr(rep, "ok", False) else "FAIL"


def _first_token_bucket(rep) -> int:
    """Bucket the first token of whichever side failed to parse."""
    raw = str(getattr(rep, "first_token", "-") or "-")
    if raw.startswith("\x7fELF"):
        return 5
    tok = raw.strip().lower()
    if tok in _TOKEN:
        return _TOKEN[tok]
    for key, val in sorted(_TOKEN.items(), key=lambda kv: -len(kv[0])):
        if key and tok.startswith(key):
            return val
    # Wrapper scripts name their status fields variously: sparc_compiler_rc=0,
    # x86_rc=0, rc=0. A leading <word>_rc= is a build command even when the
    # token is not in the table above.
    import re
    if re.match(r"^[a-z_][a-z0-9_]*_?(rc|status|result)=", tok):
        return 1
    return 0


def _worst_class(rep) -> int:
    """Index of the class with the largest share deviation, or _NO_CLASS.

    ``deviations`` is keyed by the lowercase class value ("fcom"), while
    CLASS_ORDER holds the enum names ("FCOM"). Comparing them directly always
    missed, so every code reported worst_class as none -- the one field the
    expanded layout was added to carry.
    """
    if rep is None:
        return _NO_CLASS
    devs = getattr(rep.ratios, "deviations", None) or {}
    if not devs:
        return _NO_CLASS
    name = max(devs.items(), key=lambda kv: kv[1])[0].upper()
    if name not in CLASS_ORDER:
        return _NO_CLASS
    return CLASS_ORDER.index(name)


def _to_b32(raw: bytes) -> str:
    """Big-endian bit packing, 5 bits per character, zero padded on the right."""
    n = int.from_bytes(raw, "big")
    n <<= _PAD
    out = []
    for i in range(_NCHARS - 1, -1, -1):
        out.append(_ALPHABET[(n >> (i * 5)) & 0x1F])
    return "".join(out)


def _from_b32(text: str) -> bytes:
    n = 0
    for ch in text:
        n = (n << 5) | _DECODE[ch]
    n >>= _PAD
    return n.to_bytes(_NBYTES, "big")


def _check_padding(text: str) -> None:
    """Reject a code whose padding bits are not zero.

    Currently a no-op: 25 bytes divides evenly into 40 characters. It stays so
    that a future layout change which reintroduces padding cannot silently lose
    the typo detection, and so the property is asserted rather than assumed.
    """
    if _PAD == 0:
        return
    n = 0
    for ch in text:
        n = (n << 5) | _DECODE[ch]
    if n & ((1 << _PAD) - 1):
        raise ValueError(
            "fingerprint has non-zero padding bits -- the last character is "
            "wrong (typo?)")


def encode(rep, verdict: str | None = None, cands: int = 0,
           no_compiler: bool = False) -> str:
    """Pack a Report into 29 typed characters (24 payload + 5 dashes).

    ``cands`` is the number of other files in the directory that parse as real
    listings (0-7). ``no_compiler`` records that the x86 listing was absent and
    could not be generated. Neither is in the Report because they describe the
    directory, not the comparison.
    """
    if verdict is None:
        verdict = _verdict_of(rep)

    b0 = (_VERDICT.get(verdict, 0)
          | _SIDE.get(getattr(rep, "empty_side", ""), 0) << 2
          | _SIDE.get(getattr(rep, "build_log", ""), 0) << 4
          | _SWAPPED.get(getattr(rep, "swapped", ""), 0) << 6)

    flags = 0
    if getattr(rep, "no_fp", False):
        flags |= 1
    if rep is not None and rep.ratios.ok:
        flags |= 2
    if rep is not None and rep.leaks.clean:
        flags |= 4
    if getattr(rep, "loop_trusted", False):
        flags |= 8

    b1 = (_SIDE.get(getattr(rep, "wrong_lang", ""), 0)
          | _SIDE.get(getattr(rep, "binary", ""), 0) << 2
          | flags << 4)

    lr = getattr(rep, "loop_ratios", None)
    loop_state = None if lr is None else lr.ok
    b2 = (_LOOP.get(loop_state, 0) | ((VERSION & 0x7) << 2)
          | ((min(7, max(0, int(cands))) & 0x7) << 5))

    if no_compiler:
        b1 |= 0x80    # spare high bit of byte 1

    dev = 0
    if rep is not None:
        dev = min(255, max(0, int(round(rep.ratios.worst_deviation * 255))))

    sp = _cap(rep.ratios.sparc_total if rep is not None else 0)
    xb = _cap(rep.ratios.x86_total if rep is not None else 0)

    b6 = _worst_class(rep) | (_first_token_bucket(rep) << 4)

    loop_dev = 0
    if lr is not None:
        loop_dev = min(255, max(0, int(round(lr.worst_deviation * 255))))

    only_s = _mask(getattr(rep.ratios, "only_in_sparc", ())
                   if rep is not None else ())
    only_x = _mask(getattr(rep.ratios, "only_in_x86", ())
                   if rep is not None else ())
    present_s = _mask(rep.ratios.sparc if rep is not None else ())
    present_x = _mask(rep.ratios.x86 if rep is not None else ())

    # Per-class counts for the four most common classes, both sides. This is
    # what turns "fadd share differs by 0.294" into "sparc fadd=0, x86 fadd=18"
    # -- a fact that can be checked against the listing instead of inferred.
    def _n(d, cls):
        """Look a class count up by either spelling.

        RatioComparison dicts are keyed by the lowercase enum value ("fcom");
        callers and tests may pass the uppercase name ("FCOM"). This is the
        third place in this module where comparing them directly failed
        silently, so the normalisation lives in one function.
        """
        if not d:
            return 0
        for k in (cls, cls.lower(), cls.upper()):
            if k in d:
                return d[k]
        return 0

    s_counts = [_cap(_n(rep.ratios.sparc if rep is not None else {}, c))
                for c in COUNTED]
    x_counts = [_cap(_n(rep.ratios.x86 if rep is not None else {}, c))
                for c in COUNTED]

    body = (bytes((b0, b1, b2, dev, sp, xb, b6, loop_dev))
            + struct.pack(">HHHH", only_s, only_x, present_s, present_x)
            + bytes(s_counts) + bytes(x_counts))
    chk = sum(body) & 0xFF
    raw = body + bytes((chk,))
    h = _to_b32(raw)
    return "-".join(h[i:i + 4] for i in range(0, _NCHARS, 4))


def decode(code: str) -> dict:
    """Unpack a fingerprint. Raises ValueError on a malformed or corrupt code."""
    h = "".join(ch for ch in code.upper() if ch not in "- \t\n")
    h = "".join(_FOLD.get(ch, ch) for ch in h)
    if len(h) != _NCHARS:
        raise ValueError(
            f"fingerprint must be {_NCHARS} characters, got {len(h)}")
    bad = sorted({ch for ch in h if ch not in _DECODE})
    if bad:
        raise ValueError(f"fingerprint has invalid characters: {''.join(bad)}")
    _check_padding(h)
    raw = _from_b32(h)
    (b0, b1, b2, dev, sp, xb, b6, loop_dev,
     only_s, only_x, present_s, present_x,
     q0, q1, q2, q3, q4, q5, q6, q7, chk) = _STRUCT.unpack(raw)
    s_counts = [q0, q1, q2, q3]
    x_counts = [q4, q5, q6, q7]
    ver = (b2 >> 2) & 0x7
    if ver != VERSION:
        raise ValueError(
            f"fingerprint version {ver}, expected {VERSION} -- the code was "
            f"produced by an older build; re-run analyze to get a current one")
    if (sum(raw[:24]) & 0xFF) != chk:
        raise ValueError("fingerprint checksum mismatch (typo?)")
    sparc_total = sp
    x86_total = xb
    unroll = (sparc_total / x86_total) if x86_total else 1.0
    return {
        "verdict": _VERDICT_R.get(b0 & 3, "unknown"),
        "empty_side": _SIDE_R.get((b0 >> 2) & 3, ""),
        "build_log": _SIDE_R.get((b0 >> 4) & 3, ""),
        "swapped": _SWAPPED_R.get((b0 >> 6) & 3, ""),
        "wrong_lang": _SIDE_R.get(b1 & 3, ""),
        "binary": _SIDE_R.get((b1 >> 2) & 3, ""),
        "no_fp": bool((b1 >> 4) & 1),
        "ratio_ok": bool((b1 >> 5) & 1),
        "leaks_clean": bool((b1 >> 6) & 1),
        "loop_trusted": bool((b1 >> 7) & 1),
        "no_compiler": bool((b1 >> 3) & 1),
        "loop_ratio_ok": _LOOP_R.get(b2 & 3, None),
        "candidates": (b2 >> 5) & 0x7,
        "unroll_factor": unroll,
        "worst_deviation": dev / 255.0,
        "sparc_total": sparc_total,
        "x86_total": x86_total,
        "worst_class": (CLASS_ORDER[b6 & 0xF] if (b6 & 0xF) < len(CLASS_ORDER)
                        else ""),
        "first_token": _TOKEN_R.get((b6 >> 4) & 0xF, ""),
        "loop_deviation": loop_dev / 255.0,
        "only_in_sparc": _unmask(only_s),
        "only_in_x86": _unmask(only_x),
        "present_sparc": _unmask(present_s),
        "present_x86": _unmask(present_x),
        "sparc_counts": {c: n for c, n in zip(COUNTED, s_counts)},
        "x86_counts": {c: n for c, n in zip(COUNTED, x_counts)},
    }


def describe(code: str) -> str:
    """One line naming what the code says is wrong."""
    d = decode(code)
    parts = [f"verdict={d['verdict']}"]
    if d["empty_side"]:
        parts.append(f"empty={d['empty_side']}")
    if d["build_log"]:
        parts.append(f"build-log={d['build_log']}")
    if d["swapped"]:
        parts.append(f"swapped={d['swapped']}")
    if d["wrong_lang"]:
        parts.append(f"not-asm={d['wrong_lang']}")
    if d["binary"]:
        parts.append(f"not-text={d['binary']}")
    if d["no_fp"]:
        parts.append("nofp=1")
    if d["first_token"]:
        parts.append(f"first={d['first_token']}")
    if d["candidates"]:
        parts.append(f"nearby={d['candidates']}")
    if d["no_compiler"]:
        parts.append("no-compiler=1")
    if d["only_in_sparc"]:
        parts.append("only-sparc=" + ",".join(d["only_in_sparc"]))
    if d["only_in_x86"]:
        parts.append("only-x86=" + ",".join(d["only_in_x86"]))
    parts.append(f"sp={d['sparc_total']} x86={d['x86_total']}")
    # Per-class counts, SPARC/x86, only where either side is non-zero. This is
    # the difference between "fadd share differs by 0.294" and "fadd 18/18,
    # fcom 16/10" -- the latter can be checked against the listing.
    diffs = []
    for c in COUNTED:
        s = d["sparc_counts"].get(c, 0)
        x = d["x86_counts"].get(c, 0)
        if s or x:
            name = c.lower()
            diffs.append(name if s == x else f"{name} {s}/{x}")
    if diffs:
        parts.append("cnt=" + ",".join(diffs))
    if d["present_sparc"]:
        parts.append("sparc-has=" + ",".join(
            c.lower() for c in d["present_sparc"]))
    if d["present_x86"]:
        parts.append("x86-has=" + ",".join(
            c.lower() for c in d["present_x86"]))
    dev = f"dev={d['worst_deviation']:.3f}"
    if d["worst_class"]:
        dev += f"({d['worst_class'].lower()})"
    parts.append(dev)
    parts.append(f"unf={d['unroll_factor']:.2f}")
    if d["loop_ratio_ok"] is not None:
        parts.append("loop=" + ("ok" if d["loop_ratio_ok"] else "fail"))
        parts.append(f"loopdev={d['loop_deviation']:.3f}")
    return " ".join(parts)
