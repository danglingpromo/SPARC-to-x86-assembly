"""Includes at the graph level: -I from the Makefile, and shared .inc files.

The scanner can read an include, but it has to be told where to look. The
Makefile is the authority: ``-I`` is where a project puts its ``.inc`` and
``.h`` files, and a relative ``-I`` is relative to the Makefile that wrote it.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest

from f77port import callgraph, mkparse

#: The real global declaration file from the target tree: a COMMON block with a
#: continuation line, a comment, and a ``REAL*4`` declaration. It is the shape
#: every F77 library has, and the shape that used to be misread. Its spacing is
#: deliberately messy and must not be tidied.
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
REAL_INC = FIXTURES / "trouble_sub.inc"
#: A real SPARC routine, and a caller that keeps its globals in REAL_INC.
REAL_SUB = FIXTURES / "trouble_sub.f"
REAL_CALLER = FIXTURES / "uses_globals.f"


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def node(g, name: str):
    """The node called *name*. Keys carry the file, so a bare name is not one."""
    hits = [n for n in g.nodes.values() if n.name == name]
    assert len(hits) == 1, f"expected one {name}, got {[n.key for n in hits]}"
    return hits[0]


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


class TestRealGlobalDeclarationFile:
    """``trouble_sub.inc`` is a real file from the target tree.

    It is a COMMON block with a continuation line, a comment, and a ``REAL*4``
    declaration -- the shape every F77 library keeps its globals in. A
    declaration file must contribute no routines and no calls, and must not
    stop the includer's own calls from being found.
    """

    def _tree(self, tmp_path):
        shutil.copy(REAL_INC, tmp_path / "trouble_sub.inc")
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        return tmp_path

    def test_the_declaration_file_contributes_no_routines(self, tmp_path):
        self._tree(tmp_path)
        write(tmp_path, "a.f",
              "      SUBROUTINE A(N)\n      INTEGER N\n"
              "      INCLUDE 'trouble_sub.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_the_common_block_names_are_not_calls(self, tmp_path):
        self._tree(tmp_path)
        write(tmp_path, "a.f",
              "      SUBROUTINE A(N)\n      INTEGER N\n"
              "      INCLUDE 'trouble_sub.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []
        assert node(g, "A").calls == []

    def test_the_includers_own_calls_are_still_found(self, tmp_path):
        self._tree(tmp_path)
        write(tmp_path, "a.f",
              "      SUBROUTINE A(N)\n      INTEGER N\n"
              "      INCLUDE 'trouble_sub.inc'\n      CALL B(N)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B(N)\n      INTEGER N\n"
                              "      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []
        assert node(g, "A").calls == ["B"]

    def test_a_call_inside_the_shared_file_reaches_every_includer(self,
                                                                  tmp_path):
        """A CALL in a shared include is a call the program makes, once per
        file that includes it -- which is what the compiler produces."""
        self._tree(tmp_path)
        with (tmp_path / "trouble_sub.inc").open("a") as fh:
            fh.write("      CALL SETUP(1)\n")
        for i in range(3):
            write(tmp_path, f"u{i}.f",
                  f"      SUBROUTINE U{i}(N)\n      INTEGER N\n"
                  f"      INCLUDE 'trouble_sub.inc'\n      END\n")
        write(tmp_path, "setup.f", "      SUBROUTINE SETUP(N)\n"
                                   "      INTEGER N\n      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []
        for i in range(3):
            assert node(g, f"U{i}").calls == ["SETUP"]

    def test_the_file_is_found_through_a_dash_i(self, tmp_path):
        """The real layout: the .inc lives in include/, the sources in src/."""
        write(tmp_path, "Makefile", """\
SRC = $(wildcard src/*.f)
prog: $(SRC)
\tf77 -Iinclude -o prog $(SRC)
""")
        (tmp_path / "include").mkdir()
        shutil.copy(REAL_INC, tmp_path / "include" / "trouble_sub.inc")
        write(tmp_path, "src/a.f",
              "      SUBROUTINE A(N)\n      INTEGER N\n"
              "      INCLUDE 'trouble_sub.inc'\n      CALL B(N)\n      END\n")
        write(tmp_path, "src/b.f", "      SUBROUTINE B(N)\n      INTEGER N\n"
                                   "      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []
        assert node(g, "A").calls == ["B"]

    def test_a_missing_global_file_is_reported_not_guessed(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A(N)\n      INTEGER N\n"
              "      INCLUDE 'trouble_sub.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        assert any("trouble_sub.inc" in n for n in g.notes)


class TestRealRoutineThroughTheRealInclude:
    """The real pair: ``trouble_sub.f`` and a caller that includes the real
    ``trouble_sub.inc``. This is the whole path -- messy fixed-form source, a
    shared declaration file, and a cross-file call -- on data from the target
    machine rather than a shape invented for the test.
    """

    def _tree(self, tmp_path):
        for src in (REAL_INC, REAL_SUB, REAL_CALLER):
            shutil.copy(src, tmp_path / src.name)
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nprog: $(SRC)\n")
        return callgraph.build([tmp_path])

    def test_both_real_routines_are_found(self, tmp_path):
        g = self._tree(tmp_path)
        assert {n.name for n in g.nodes.values()} == {"TROUBLE", "USEGLOB"}

    def test_the_real_call_resolves(self, tmp_path):
        g = self._tree(tmp_path)
        assert g.unresolved == []
        assert node(g, "USEGLOB").calls == ["TROUBLE"]

    def test_the_messy_common_block_adds_no_routines(self, tmp_path):
        """The continuation line and the REAL*4 must not read as definitions."""
        g = self._tree(tmp_path)
        assert len(g.nodes) == 2

    def test_the_common_block_names_are_not_calls(self, tmp_path):
        g = self._tree(tmp_path)
        assert node(g, "USEGLOB").calls == ["TROUBLE"]

    def test_the_real_routine_is_attributed_to_its_own_file(self, tmp_path):
        g = self._tree(tmp_path)
        assert node(g, "TROUBLE").file.name == "trouble_sub.f"

    def test_the_caller_is_attributed_to_its_own_file(self, tmp_path):
        g = self._tree(tmp_path)
        assert node(g, "USEGLOB").file.name == "uses_globals.f"

    def test_the_include_is_not_a_routine_of_its_own(self, tmp_path):
        g = self._tree(tmp_path)
        assert "trouble_sub.inc" not in {n.file.name for n in g.nodes.values()}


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
