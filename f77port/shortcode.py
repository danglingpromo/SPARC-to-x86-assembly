"""Short codes a person can read off a screen and type back.

A hex digest is not typeable: sixteen characters of ``0-9a-f`` are easy to
misread and impossible to check by eye. Crockford base32 omits ``I``, ``L``,
``O`` and ``U``, so the characters people actually confuse -- ``0``/``O`` and
``1``/``I``/``l`` -- cannot collide, and no code spells a rude word.

The code is a fingerprint, not a message. It answers "is this the same as
that", which is all a fixed-length string can do. What the difference *means*
is the job of :mod:`f77port.diagnose`.
"""

from __future__ import annotations

import hashlib

#: Crockford's alphabet: no I, L, O or U.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

#: What a reader may type for a character they misread. Crockford's own rule.
CONFUSABLE = str.maketrans({"O": "0", "I": "1", "L": "1", "U": "V"})

#: Characters in a code. 16 x 5 bits = 80 bits, far more than enough to tell
#: two graphs apart, and short enough to type.
LENGTH = 16

#: Characters per group. Cosmetic: a run of sixteen is hard to keep your place
#: in, and :func:`normalise` strips the dashes anyway.
GROUP = 4


def code(blob: str) -> str:
    """A fixed-length code for *blob*, grouped for reading."""
    digest = hashlib.sha256(blob.encode()).digest()
    # 16 characters x 5 bits = 80 bits, so the first ten bytes are enough.
    bits = int.from_bytes(digest[:10], "big")
    chars = [ALPHABET[(bits >> (5 * i)) & 31] for i in range(LENGTH)]
    text = "".join(reversed(chars))
    return "-".join(text[i:i + GROUP] for i in range(0, LENGTH, GROUP))


def normalise(text: str) -> str:
    """A typed code in canonical form, so a misread character still matches.

    Dashes, spaces and case are ignored, and the characters Crockford says are
    confusable are folded: ``O`` to ``0``, ``I`` and ``L`` to ``1``.
    """
    cleaned = "".join(ch for ch in text.upper() if ch.isalnum())
    cleaned = cleaned.translate(CONFUSABLE)
    return "-".join(cleaned[i:i + GROUP] for i in range(0, len(cleaned), GROUP))


def is_well_formed(text: str) -> bool:
    """Whether *text* is a code of the right length, after normalising."""
    return len(normalise(text).replace("-", "")) == LENGTH
