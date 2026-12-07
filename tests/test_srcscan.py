"""The source scanners must find routines and calls, and nothing else.

A false call is worse than a missed one: it puts an edge in the graph that
sends the reader to a file that has nothing to do with the problem. So the
tests here are as much about what is *not* reported as what is.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import srcscan


def write(tmp_path: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = tmp_path / name
    p.write_text(text)
    return p


class TestFortranFixedForm:
    def test_subroutine_is_found(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE SPLINE(X, N)
      REAL X(N)
      INTEGER N
      END
""")
        res = srcscan.scan_fortran(p)
        assert [r.name for r in res.routines] == ["SPLINE"]

    def test_function_is_found(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      REAL FUNCTION F(X)
      REAL X
      F = X * 2.0
      END
""")
        assert [r.name for r in srcscan.scan_fortran(p).routines] == ["F"]

    def test_program_is_found(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      PROGRAM MAIN
      CALL SPLINE(1.0, 2)
      END
""")
        assert [r.name for r in srcscan.scan_fortran(p).routines] == ["MAIN"]

    def test_call_is_found(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      CALL C(2)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == ["B", "C"]

    def test_comment_lines_are_ignored(self, tmp_path):
        p = write(tmp_path, "a.f", """\
C     CALL NOTREAL(1)
*     CALL ALSFAKE(2)
      SUBROUTINE A
      END
""")
        res = srcscan.scan_fortran(p)
        assert [r.name for r in res.routines] == ["A"]
        assert res.routines[0].calls == []

    def test_inline_comment_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      X = 1.0  ! CALL NOTREAL(1)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == []

    def test_call_in_a_string_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      WRITE(6,*) 'CALL NOTREAL(1)'
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == []

    def test_continuation_line_is_joined(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1,
     &       2)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == ["B"]

    def test_label_does_not_hide_the_statement(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
   10 CALL B(1)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == ["B"]

    def test_intrinsic_is_not_a_call(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      X = SQRT(2.0)
      Y = ABS(-1.0)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == []

    def test_external_declaration_is_recorded(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      EXTERNAL TRIDIAG
      END
""")
        assert srcscan.scan_fortran(p).routines[0].external_decls == ["TRIDIAG"]

    def test_two_routines_in_one_file(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      END
      SUBROUTINE B(N)
      INTEGER N
      END
""")
        res = srcscan.scan_fortran(p)
        assert [r.name for r in res.routines] == ["A", "B"]
        assert res.routines[0].calls == ["B"]
        assert res.routines[1].calls == []

    def test_line_numbers_are_reported(self, tmp_path):
        p = write(tmp_path, "a.f", """\
C     a comment
      SUBROUTINE A
      END
""")
        assert srcscan.scan_fortran(p).routines[0].line == 2

    def test_debug_lines_are_ignored(self, tmp_path):
        p = write(tmp_path, "a.f", """\
      SUBROUTINE A
D     CALL NOTREAL(1)
      END
""")
        assert srcscan.scan_fortran(p).routines[0].calls == []


class TestFortranFreeForm:
    def test_free_form_subroutine(self, tmp_path):
        p = write(tmp_path, "a.f90", """\
subroutine spline(x, n)
  real :: x(n)
  integer :: n
  call tridiag(x, n)
end subroutine spline
""")
        res = srcscan.scan_fortran(p)
        assert [r.name for r in res.routines] == ["spline"]
        assert res.routines[0].calls == ["tridiag"]

    def test_ampersand_continuation(self, tmp_path):
        p = write(tmp_path, "a.f90", """\
subroutine a
  call b(1, &
         2)
end subroutine
""")
        assert srcscan.scan_fortran(p).routines[0].calls == ["b"]

    def test_bang_comment(self, tmp_path):
        p = write(tmp_path, "a.f90", """\
subroutine a
  x = 1.0  ! call notreal(1)
end subroutine
""")
        assert srcscan.scan_fortran(p).routines[0].calls == []


class TestC:
    def test_function_definition_is_found(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int spline(double *x, int n)
{
    return 0;
}
""")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["spline"]

    def test_call_is_found(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    b(1);
    c(2);
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == ["b", "c"]

    def test_prototype_is_not_a_definition(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int helper(int n);
int a(void)
{
    return helper(1);
}
""")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["a"]

    def test_library_call_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    printf("hi");
    malloc(10);
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []

    def test_keyword_is_not_a_call(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(int n)
{
    if (n > 0) { return 1; }
    while (n < 0) { n++; }
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []

    def test_block_comment_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    /* b(1); */
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []

    def test_multiline_block_comment_does_not_swallow_code(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    /* a comment
       over lines */
    b(1);
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == ["b"]

    def test_line_comment_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    // b(1);
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []

    def test_call_in_a_string_is_ignored(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    printf("b(1)");
    return 0;
}
""")
        assert srcscan.scan_c(p).routines[0].calls == []

    def test_two_functions(self, tmp_path):
        p = write(tmp_path, "a.c", """\
int a(void)
{
    return b();
}

int b(void)
{
    return 0;
}
""")
        res = srcscan.scan_c(p)
        assert [r.name for r in res.routines] == ["a", "b"]
        assert res.routines[0].calls == ["b"]


class TestDispatch:
    @pytest.mark.parametrize("name,lang", [
        ("a.f", "fortran"), ("a.F", "fortran"), ("a.f90", "fortran"),
        ("a.for", "fortran"), ("a.f77", "fortran"),
        ("a.c", "c"), ("a.cpp", "c"), ("a.cc", "c"),
    ])
    def test_language_of(self, tmp_path, name, lang):
        assert srcscan.language_of(pathlib.Path(name)) == lang

    @pytest.mark.parametrize("name", [
        "a.py", "a.txt", "a.s", "a.o", "a.md",
        # An include file is not a translation unit: scanning it standalone
        # would invent a routine for every declaration block.
        "a.h", "a.inc", "a.hpp", "a.hh",
    ])
    def test_unknown_suffix(self, name):
        assert srcscan.language_of(pathlib.Path(name)) is None

    def test_scan_file_dispatches(self, tmp_path):
        p = write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        assert srcscan.scan_file(p).routines[0].name == "A"

    def test_scan_file_ignores_unknown(self, tmp_path):
        p = write(tmp_path, "a.txt", "SUBROUTINE A")
        assert srcscan.scan_file(p).routines == []
