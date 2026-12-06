"""The f77() snippet helper used by the numeric tests."""

from __future__ import annotations

from .fortran import f77


def test_statements_land_in_column_seven():
    text = f77("""
        SUBROUTINE S(A)
        RETURN
        END
    """)
    for line in text.splitlines():
        assert line.startswith("      ")


def test_comment_stays_in_column_one():
    text = f77("""
        C     a comment
        END
    """)
    assert text.splitlines()[0] == "C     a comment"


def test_blank_lines_are_preserved():
    text = f77("""
        SUBROUTINE S

        END
    """)
    assert "" in text.splitlines()


def test_output_ends_with_one_newline():
    text = f77("""
        END
    """)
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_parses_as_a_signature():
    from f77port import numeric

    sig = numeric.parse_signature(f77("""
        SUBROUTINE S(A, N)
        REAL A
        INTEGER N
        RETURN
        END
    """))
    assert [(a.name, a.kind) for a in sig.args] == [("A", "real"), ("N", "int")]
