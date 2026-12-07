"""The scanners must read through includes.

A routine whose calls all live in a shared ``.inc`` or ``.h`` looked like a
leaf, and every call into it was unresolved. These tests pin the fix at the
scanner level, where the attribution happens.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import includes, srcscan


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def resolver(tmp_path, *dirs):
    return includes.Resolver(search_dirs=[tmp_path / d for d in dirs],
                             root=tmp_path)


class TestFortranInclude:
    def test_a_call_inside_an_include_is_attributed(self, tmp_path):
        write(tmp_path, "calls.inc", "      CALL SPLINE(1.0, 2)\n")
        p = write(tmp_path, "main.f", """\
      PROGRAM MAIN
      INCLUDE 'calls.inc'
      END
""")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].calls == ["SPLINE"]

    def test_several_calls_in_one_include(self, tmp_path):
        write(tmp_path, "calls.inc",
              "      CALL A(1)\n      CALL B(2)\n")
        p = write(tmp_path, "main.f",
                  "      PROGRAM M\n      INCLUDE 'calls.inc'\n      END\n")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].calls == ["A", "B"]

    def test_a_nested_include_is_followed(self, tmp_path):
        write(tmp_path, "outer.inc", "      INCLUDE 'inner.inc'\n")
        write(tmp_path, "inner.inc", "      CALL DEEP(1)\n")
        p = write(tmp_path, "main.f",
                  "      PROGRAM M\n      INCLUDE 'outer.inc'\n      END\n")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].calls == ["DEEP"]

    def test_an_include_in_a_search_dir(self, tmp_path):
        write(tmp_path, "include/calls.inc", "      CALL SPLINE(1)\n")
        p = write(tmp_path, "src/main.f",
                  "      PROGRAM M\n      INCLUDE 'calls.inc'\n      END\n")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path, "include"))
        assert res.routines[0].calls == ["SPLINE"]

    def test_a_declaration_include_does_not_invent_calls(self, tmp_path):
        write(tmp_path, "decls.inc", "      REAL A(N)\n      INTEGER N\n")
        p = write(tmp_path, "s.f", """\
      SUBROUTINE S(A, N)
      INCLUDE 'decls.inc'
      END
""")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].calls == []

    def test_without_a_resolver_the_include_is_ignored(self, tmp_path):
        """The old behaviour, kept so the difference is visible."""
        write(tmp_path, "calls.inc", "      CALL SPLINE(1)\n")
        p = write(tmp_path, "main.f",
                  "      PROGRAM M\n      INCLUDE 'calls.inc'\n      END\n")
        res = srcscan.scan_fortran(p)
        assert res.routines[0].calls == []

    def test_a_missing_include_does_not_break_the_scan(self, tmp_path):
        p = write(tmp_path, "main.f",
                  "      PROGRAM M\n      INCLUDE 'nope.inc'\n"
                  "      CALL SPLINE(1)\n      END\n")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].calls == ["SPLINE"]

    def test_a_cycle_does_not_hang(self, tmp_path):
        write(tmp_path, "a.inc", "      INCLUDE 'b.inc'\n")
        write(tmp_path, "b.inc", "      INCLUDE 'a.inc'\n")
        p = write(tmp_path, "main.f",
                  "      PROGRAM M\n      INCLUDE 'a.inc'\n      END\n")
        res = srcscan.scan_fortran(p, resolver=resolver(tmp_path))
        assert res.routines[0].name == "M"


class TestCInclude:
    def test_an_inline_function_in_a_header_is_found(self, tmp_path):
        write(tmp_path, "ops.h",
              "static inline int scale(int v) { return helper(v); }\n")
        p = write(tmp_path, "main.c", """\
#include "ops.h"
int run(int n)
{
    return scale(n);
}
""")
        res = srcscan.scan_c(p, resolver=resolver(tmp_path))
        names = {r.name for r in res.routines}
        assert "scale" in names
        assert "run" in names

    def test_the_inline_function_keeps_its_calls(self, tmp_path):
        write(tmp_path, "ops.h",
              "static inline int scale(int v) { return helper(v); }\n")
        p = write(tmp_path, "main.c", '#include "ops.h"\nint run(int n)\n'
                                      '{\n    return scale(n);\n}\n')
        res = srcscan.scan_c(p, resolver=resolver(tmp_path))
        scale = next(r for r in res.routines if r.name == "scale")
        assert scale.calls == ["helper"]

    def test_a_system_include_is_not_read(self, tmp_path):
        p = write(tmp_path, "main.c", "#include <stdio.h>\n"
                                      "int run(void)\n{\n    return 0;\n}\n")
        res = srcscan.scan_c(p, resolver=resolver(tmp_path))
        assert [r.name for r in res.routines] == ["run"]


class TestCMacros:
    def test_a_macro_that_expands_to_a_call_is_recorded(self, tmp_path):
        p = write(tmp_path, "main.c", """\
#define CHECK(x) validate(x)
int run(int n)
{
    CHECK(n);
    return 0;
}
""")
        res = srcscan.scan_c(p)
        run = next(r for r in res.routines if r.name == "run")
        assert "CHECK" in run.calls
        assert "validate" in run.calls

    def test_a_macro_with_no_call_adds_nothing(self, tmp_path):
        p = write(tmp_path, "main.c", """\
#define MAX(a,b) ((a) > (b) ? (a) : (b))
int run(int n)
{
    return MAX(n, 1);
}
""")
        res = srcscan.scan_c(p)
        run = next(r for r in res.routines if r.name == "run")
        assert "MAX" in run.calls
        assert len(run.calls) == 1

    def test_a_macro_calling_a_library_function_is_ignored(self, tmp_path):
        p = write(tmp_path, "main.c", """\
#define LOG(x) printf(x)
int run(void)
{
    LOG("hi");
    return 0;
}
""")
        res = srcscan.scan_c(p)
        run = next(r for r in res.routines if r.name == "run")
        assert "printf" not in run.calls

    def test_a_macro_from_a_header_is_visible(self, tmp_path):
        write(tmp_path, "ops.h", "#define CHECK(x) validate(x)\n")
        p = write(tmp_path, "main.c", '#include "ops.h"\nint run(int n)\n'
                                      '{\n    CHECK(n);\n    return 0;\n}\n')
        res = srcscan.scan_c(p, resolver=resolver(tmp_path))
        run = next(r for r in res.routines if r.name == "run")
        assert "validate" in run.calls


class TestOneLineDefinitions:
    def test_a_one_line_function_is_found(self, tmp_path):
        p = write(tmp_path, "a.c", "int helper(int v) { return v; }\n")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["helper"]

    def test_two_one_line_functions(self, tmp_path):
        p = write(tmp_path, "a.c",
                  "int a(void) { return 0; }\nint b(void) { return 1; }\n")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["a", "b"]

    def test_a_one_line_function_keeps_its_calls(self, tmp_path):
        p = write(tmp_path, "a.c", "int a(void) { return b(); }\n")
        assert srcscan.scan_c(p).routines[0].calls == ["b"]

    def test_a_brace_on_the_next_line_still_works(self, tmp_path):
        p = write(tmp_path, "a.c", "int a(void)\n{\n    return 0;\n}\n")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["a"]

    def test_a_prototype_is_not_a_definition(self, tmp_path):
        p = write(tmp_path, "a.c", "int helper(int n);\n"
                                   "int a(void)\n{\n    return 0;\n}\n")
        assert [r.name for r in srcscan.scan_c(p).routines] == ["a"]


class TestIncludeFilesAreNotTranslationUnits:
    @pytest.mark.parametrize("name", ["a.inc", "a.h", "a.hpp"])
    def test_an_include_file_is_not_scanned_alone(self, name):
        assert srcscan.language_of(pathlib.Path(name)) is None

    def test_scan_file_returns_nothing_for_an_include(self, tmp_path):
        p = write(tmp_path, "a.inc", "      CALL SPLINE(1)\n")
        assert srcscan.scan_file(p).routines == []
