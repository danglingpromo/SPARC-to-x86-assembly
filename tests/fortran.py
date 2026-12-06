"""Helpers for writing Fortran snippets in tests without escape noise.

A test that exercises the signature parser needs a few lines of Fortran, not a
fixture file: the snippet *is* the input under test, and moving it to disk
separates the assertion from the thing it asserts. What made those snippets
unreadable was not their size but the ``\\n`` and column-1 indentation, so this
module fixes the formatting instead of the location.

``f77()`` takes the statements as written and applies the fixed-form rules the
parser expects: a statement starts in column 7, a ``C`` in column 1 is a
comment, and a blank line is blank. That is the same convention the real
sources use, so a snippet reads like the Fortran it stands for.
"""

from __future__ import annotations

import textwrap


def f77(source: str) -> str:
    """Render a fixed-form Fortran snippet from an indented block.

    Statements are indented to column 7, which is where fixed-form Fortran
    requires them. Lines that already start with ``C``/``c``/``*`` in column 1
    are left alone so a comment stays a comment.

    Example::

        f77('''
            SUBROUTINE S(A, N)
            REAL A
            INTEGER N
            RETURN
            END
        ''')
    """
    out: list[str] = []
    for line in textwrap.dedent(source).strip("\n").splitlines():
        stripped = line.strip()
        if not stripped:
            out.append("")
        elif stripped[0] in "Cc*!":
            out.append(stripped)
        else:
            out.append("      " + stripped)
    return "\n".join(out) + "\n"
