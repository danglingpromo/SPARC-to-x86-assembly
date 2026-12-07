"""Includes at the graph level: -I from the Makefile, and shared .inc files.

The scanner can read an include, but it has to be told where to look. The
Makefile is the authority: ``-I`` is where a project puts its ``.inc`` and
``.h`` files, and a relative ``-I`` is relative to the Makefile that wrote it.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, mkparse


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


class TestIncludeDirsFromMakefile:
    def test_a_dash_i_in_a_recipe_is_recorded(self, tmp_path):
        write(tmp_path, "Makefile", "prog:\n\tgcc -Iinclude -o prog a.c\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert str(tmp_path / "include") in plan.include_dirs

    def test_a_dash_i_in_a_variable_is_recorded(self, tmp_path):
        write(tmp_path, "Makefile", "CFLAGS = -Iinclude\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert str(tmp_path / "include") in plan.include_dirs

    def test_a_relative_dash_i_resolves_against_its_makefile(self, tmp_path):
        write(tmp_path, "sub/Makefile", "CFLAGS = -I../include\n")
        plan = mkparse.read_makefile(tmp_path / "sub/Makefile")
        assert str(tmp_path / "include") in plan.include_dirs

    def test_an_absolute_dash_i_is_kept(self, tmp_path):
        write(tmp_path, "Makefile", "CFLAGS = -I/opt/inc\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert "/opt/inc" in plan.include_dirs

    def test_a_dash_i_from_an_include_is_propagated(self, tmp_path):
        write(tmp_path, "flags.mk", "CFLAGS = -Iinclude\n")
        write(tmp_path, "Makefile", "include flags.mk\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert str(tmp_path / "include") in plan.include_dirs


class TestSharedIncludes:
    def test_a_call_in_a_shared_inc_resolves(self, tmp_path):
        write(tmp_path, "Makefile", """\
SRC = $(wildcard src/*.f)
prog: $(SRC)
\tgfortran -Iinclude -o prog $(SRC)
""")
        write(tmp_path, "include/calls.inc", "      CALL SPLINE(1)\n")
        write(tmp_path, "src/main.f",
              "      PROGRAM M\n      INCLUDE 'calls.inc'\n      END\n")
        write(tmp_path, "src/spline.f",
              "      SUBROUTINE SPLINE(N)\n      INTEGER N\n      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []

    def test_a_declaration_inc_does_not_create_routines(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        write(tmp_path, "globals.inc", "      COMMON /BLK/ X\n      REAL X\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      INCLUDE 'globals.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_an_inc_is_not_scanned_as_its_own_routine(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "orphan.inc", "      SUBROUTINE GHOST\n      END\n")
        g = callgraph.build([tmp_path])
        assert "GHOST" not in {n.name for n in g.nodes.values()}

    def test_a_missing_include_is_reported(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      INCLUDE 'nope.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        assert any("unresolved include" in n for n in g.notes)

    def test_a_missing_include_is_reported_once(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        for i in range(3):
            write(tmp_path, f"a{i}.f",
                  f"      SUBROUTINE A{i}\n      INCLUDE 'nope.inc'\n"
                  f"      END\n")
        g = callgraph.build([tmp_path])
        notes = [n for n in g.notes if "unresolved include" in n]
        assert len(notes) == 1


class TestCHeaderIncludes:
    def test_an_inline_function_in_a_header_is_in_the_graph(self, tmp_path):
        write(tmp_path, "Makefile", """\
CFLAGS = -Iinclude
SRC = $(wildcard src/*.c)
prog: $(SRC)
\tgcc -o prog $(SRC) $(CFLAGS)
""")
        write(tmp_path, "include/ops.h",
              "static inline int scale(int v) { return helper(v); }\n")
        write(tmp_path, "src/main.c",
              '#include "ops.h"\nint run(int n)\n{\n    return scale(n);\n}\n')
        write(tmp_path, "src/helper.c",
              "int helper(int v) { return v; }\n")
        g = callgraph.build([tmp_path])
        names = {n.name for n in g.nodes.values()}
        assert {"run", "scale", "helper"} <= names

    def test_the_inline_call_resolves(self, tmp_path):
        write(tmp_path, "Makefile", """\
CFLAGS = -Iinclude
SRC = $(wildcard src/*.c)
prog: $(SRC)
\tgcc -o prog $(SRC) $(CFLAGS)
""")
        write(tmp_path, "include/ops.h",
              "static inline int scale(int v) { return helper(v); }\n")
        write(tmp_path, "src/main.c",
              '#include "ops.h"\nint run(int n)\n{\n    return scale(n);\n}\n')
        write(tmp_path, "src/helper.c", "int helper(int v) { return v; }\n")
        g = callgraph.build([tmp_path])
        assert "run -> scale" not in g.unresolved
        assert "scale -> helper" not in g.unresolved


class TestNestedWithIncludes:
    def test_a_submake_include_dir_is_used(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile", """\
SRC = $(wildcard *.f)
prog: $(SRC)
\tgfortran -I../include -o prog $(SRC)
""")
        write(tmp_path, "include/calls.inc", "      CALL SPLINE(1)\n")
        write(tmp_path, "main/m.f",
              "      PROGRAM M\n      INCLUDE 'calls.inc'\n      END\n")
        write(tmp_path, "main/spline.f",
              "      SUBROUTINE SPLINE(N)\n      INTEGER N\n      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []
