"""Compact, hand-typeable encoding of a comparison report.

The target machine is air-gapped from the development machine: assembly cannot
be copied back, but a short code can be typed. This module packs the facts that
drive a diagnosis into 24 characters and unpacks them again.

Why 28 and not 20: the first layout dropped the single most actionable field in
the receipt -- the ``(fcom)`` in ``dev=0.077(fcom)``, which names *which* class
diverged. A code that says "something is off by 0.077" is much less useful than
one that says "fcom is off by 0.077". Four bits for the class and eight for the
loop-body deviation cost eight characters and buy the diagnosis.

Crockford base32 drops I, L, O and U, so the four characters most often
confused with 1, 1, 0 and V cannot appear. Lowercase is accepted on input and
normalised, and the dashes are cosmetic -- they group the code into quads for
reading aloud, and are stripped before decoding.

The encoding is lossy in the numbers (totals cap at 255, deviations quantise to
1/255) and lossless in the diagnosis (verdict, which side is broken, which
classes leaked, which class diverged). The diagnosis is what a reader acts on;
the exact totals are not.

Layout (14 bytes, big-endian), packed into 23 base32 chars:

    byte 0      verdict(2) empty_side(2) build_log(2) swapped(2)
    byte 1      wrong_lang(2) binary(2) flags(4)
    byte 2      loop_ratio_ok(2) unroll(6)
    byte 3      worst_deviation (0..255)
    byte 4      sparc_total (capped 255)
    byte 5      x86_total   (capped 255)
    byte 6      worst_class (4 bits, 15 = none)
    byte 7      loop_deviation (0..255)
    bytes 8-9   classes only on the SPARC side
    bytes 10-11 classes only on the x86 side
    byte 12     checksum (sum of bytes 0-11, mod 256)
    byte 13     version (high nibble) | 0 (low nibble)

The set of classes present on the SPARC side is not stored: it is exactly
only_in_sparc plus whatever the x86 side also has, so it is derivable and
storing it would cost two characters for nothing.

Class bit positions come from CLASS_ORDER, which is frozen: a code typed today
still decodes after the enum gains members. Never reorder it; append only.
"""

from __future__ import annotations

import struct

VERSION = 1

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

_VERDICT = {"unknown": 0, "PASS": 1, "FAIL": 2, "EMPTY": 3}
_VERDICT_R = {v: k for k, v in _VERDICT.items()}
_SIDE = {"": 0, "sparc": 1, "x86": 2, "both": 3}
_SIDE_R = {v: k for k, v in _SIDE.items()}
_SWAPPED = {"": 0, "sparc-is-x86": 1, "x86-is-sparc": 2}
_SWAPPED_R = {v: k for k, v in _SWAPPED.items()}
_LOOP = {None: 0, True: 1, False: 2}
_LOOP_R = {v: k for k, v in _LOOP.items()}

_STRUCT = struct.Struct(">BBBBBBBBHHBB")
_NBYTES = _STRUCT.size          # 14
_NCHARS = 23                    # ceil(14 * 8 / 5)
_PAD = _NCHARS * 5 - _NBYTES * 8    # 3

#: Sentinel for "no class diverged" in the 4-bit worst_class field.
_NO_CLASS = 15


def _mask(names) -> int:
    m = 0
    for n in names or ():
        if n in CLASS_ORDER:
            m |= 1 << CLASS_ORDER.index(n)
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
    if rep.ratios.ok and rep.leaks.clean:
        return "PASS"
    return "FAIL"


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

    14 bytes is 112 bits; 23 characters is 115 bits, so the last character
    carries two real bits and three padding bits. Without this check a typo in
    the final character is invisible: 87.5% of the possible wrong values decode
    to the same payload, and the checksum cannot see them because it is
    computed over the bytes, not the characters. Measured on the 20-character
    layout: changing the last character of a valid code from 0 to 1 decoded
    cleanly to the same report.
    """
    n = 0
    for ch in text:
        n = (n << 5) | _DECODE[ch]
    if n & ((1 << _PAD) - 1):
        raise ValueError(
            "fingerprint has non-zero padding bits -- the last character is "
            "wrong (typo?)")


def encode(rep, verdict: str | None = None) -> str:
    """Pack a Report into 24 base32 characters, grouped for typing."""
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
    unroll = 0
    if rep is not None:
        unroll = min(63, max(0, int(round(rep.ratios.unroll_factor * 8))))
    b2 = _LOOP.get(loop_state, 0) | (unroll << 2)

    dev = 0
    if rep is not None:
        dev = min(255, max(0, int(round(rep.ratios.worst_deviation * 255))))

    sp = _cap(rep.ratios.sparc_total if rep is not None else 0)
    xb = _cap(rep.ratios.x86_total if rep is not None else 0)

    b6 = _worst_class(rep)

    loop_dev = 0
    if lr is not None:
        loop_dev = min(255, max(0, int(round(lr.worst_deviation * 255))))

    only_s = _mask(getattr(rep.ratios, "only_in_sparc", ())
                   if rep is not None else ())
    only_x = _mask(getattr(rep.ratios, "only_in_x86", ())
                   if rep is not None else ())

    body = (bytes((b0, b1, b2, dev, sp, xb, b6, loop_dev))
            + struct.pack(">HH", only_s, only_x))
    chk = sum(body) & 0xFF
    raw = body + bytes((chk, VERSION << 4))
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
     only_s, only_x, chk, ver) = _STRUCT.unpack(raw)
    ver >>= 4
    if ver != VERSION:
        raise ValueError(f"fingerprint version {ver}, expected {VERSION}")
    if (sum(raw[:12]) & 0xFF) != chk:
        raise ValueError("fingerprint checksum mismatch (typo?)")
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
        "loop_ratio_ok": _LOOP_R.get(b2 & 3, None),
        "unroll_factor": (b2 >> 2) / 8.0,
        "worst_deviation": dev / 255.0,
        "sparc_total": sp,
        "x86_total": xb,
        "worst_class": (CLASS_ORDER[b6] if b6 < len(CLASS_ORDER) else ""),
        "loop_deviation": loop_dev / 255.0,
        "only_in_sparc": _unmask(only_s),
        "only_in_x86": _unmask(only_x),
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
    if d["only_in_sparc"]:
        parts.append("only-sparc=" + ",".join(d["only_in_sparc"]))
    if d["only_in_x86"]:
        parts.append("only-x86=" + ",".join(d["only_in_x86"]))
    parts.append(f"sp={d['sparc_total']} x86={d['x86_total']}")
    dev = f"dev={d['worst_deviation']:.3f}"
    if d["worst_class"]:
        dev += f"({d['worst_class'].lower()})"
    parts.append(dev)
    parts.append(f"unf={d['unroll_factor']:.2f}")
    if d["loop_ratio_ok"] is not None:
        parts.append("loop=" + ("ok" if d["loop_ratio_ok"] else "fail"))
        parts.append(f"loopdev={d['loop_deviation']:.3f}")
    return " ".join(parts)
