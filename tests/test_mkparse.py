"""The Makefile reader must find the sources and libraries a build uses.

Every test here is a Makefile idiom that appears in real Fortran projects. The
reader is static -- it never runs a recipe -- so the tests are about reading
declarations correctly, not about executing anything.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import mkparse


def write(tmp_path: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def touch(tmp_path: pathlib.Path, name: str) -> pathlib.Path:
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("")
    return p


class TestVariables:
    def test_simple_assignment(self, tmp_path):
        mf = write(tmp_path, "Makefile", "FC = gfortran\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("FC") == "gfortran"

    def test_immediate_assignment(self, tmp_path):
        mf = write(tmp_path, "Makefile", "FC := gfortran\n")
        assert mkparse.read_makefile(mf).value("FC") == "gfortran"

    def test_conditional_assignment_does_not_overwrite(self, tmp_path):
        mf = write(tmp_path, "Makefile", "FC = a\nFC ?= b\n")
        assert mkparse.read_makefile(mf).value("FC") == "a"

    def test_conditional_assignment_sets_when_absent(self, tmp_path):
        mf = write(tmp_path, "Makefile", "FC ?= b\n")
        assert mkparse.read_makefile(mf).value("FC") == "b"

    def test_append(self, tmp_path):
        mf = write(tmp_path, "Makefile", "F = -O2\nF += -g\n")
        assert mkparse.read_makefile(mf).value("F") == "-O2 -g"

    def test_variable_reference(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x\nB = $(A)/y\n")
        assert mkparse.read_makefile(mf).value("B") == "x/y"

    def test_brace_reference(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x\nB = ${A}/y\n")
        assert mkparse.read_makefile(mf).value("B") == "x/y"

    def test_undefined_variable_expands_to_nothing(self, tmp_path):
        mf = write(tmp_path, "Makefile", "B = $(NOPE)/y\n")
        assert mkparse.read_makefile(mf).value("B") == "/y"

    def test_comment_is_stripped(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x  # trailing\n")
        assert mkparse.read_makefile(mf).value("A") == "x"

    def test_escaped_hash_is_kept(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x \\# y\n")
        assert "#" in mkparse.read_makefile(mf).value("A")

    def test_line_continuation(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = one \\\n    two\n")
        assert mkparse.read_makefile(mf).value("A") == "one two"


class TestSubstitutionReferences:
    def test_suffix_substitution(self, tmp_path):
        """$(SRC:.f=.o) is a suffix substitution, not a whole-word match."""
        mf = write(tmp_path, "Makefile", "SRC = a.f b.f\nOBJ = $(SRC:.f=.o)\n")
        assert mkparse.read_makefile(mf).value("OBJ") == "a.o b.o"

    def test_suffix_substitution_leaves_other_words(self, tmp_path):
        mf = write(tmp_path, "Makefile", "SRC = a.f b.c\nOBJ = $(SRC:.f=.o)\n")
        assert mkparse.read_makefile(mf).value("OBJ") == "a.o b.c"

    def test_percent_substitution(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "SRC = a.f b.f\nOBJ = $(SRC:%.f=%.o)\n")
        assert mkparse.read_makefile(mf).value("OBJ") == "a.o b.o"


class TestFunctions:
    def test_wildcard(self, tmp_path):
        touch(tmp_path, "src/a.f")
        touch(tmp_path, "src/b.f")
        mf = write(tmp_path, "Makefile", "SRC = $(wildcard src/*.f)\n")
        plan = mkparse.read_makefile(mf)
        assert "a.f" in plan.value("SRC")
        assert "b.f" in plan.value("SRC")

    def test_patsubst(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "OBJ = $(patsubst %.f,%.o,a.f b.f)\n")
        assert mkparse.read_makefile(mf).value("OBJ") == "a.o b.o"

    def test_addprefix(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(addprefix obj/,a.o b.o)\n")
        assert mkparse.read_makefile(mf).value("P") == "obj/a.o obj/b.o"

    def test_addsuffix(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(addsuffix .o,a b)\n")
        assert mkparse.read_makefile(mf).value("P") == "a.o b.o"

    def test_notdir(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(notdir src/a.f lib/b.f)\n")
        assert mkparse.read_makefile(mf).value("P") == "a.f b.f"

    def test_basename(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(basename src/a.f)\n")
        assert mkparse.read_makefile(mf).value("P") == "src/a"

    def test_subst(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(subst a,b,aaa)\n")
        assert mkparse.read_makefile(mf).value("P") == "bbb"

    def test_strip(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(strip  a   b  )\n")
        assert mkparse.read_makefile(mf).value("P") == "a b"

    def test_sort_deduplicates(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(sort b a b)\n")
        assert mkparse.read_makefile(mf).value("P") == "a b"

    def test_filter(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(filter %.f,a.f b.c c.f)\n")
        assert mkparse.read_makefile(mf).value("P") == "a.f c.f"

    def test_filter_out(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(filter-out %.f,a.f b.c)\n")
        assert mkparse.read_makefile(mf).value("P") == "b.c"

    def test_firstword_lastword(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = $(firstword x y z)\n"
                                        "B = $(lastword x y z)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A") == "x"
        assert plan.value("B") == "z"

    def test_word_and_words(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = $(word 2,x y z)\n"
                                        "B = $(words x y z)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A") == "y"
        assert plan.value("B") == "3"

    def test_if_function(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = $(if x,yes,no)\n"
                                        "B = $(if ,yes,no)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A") == "yes"
        assert plan.value("B") == "no"

    def test_foreach(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "P = $(foreach d,a b,$(d)/x)\n")
        assert mkparse.read_makefile(mf).value("P") == "a/x b/x"


class TestShellIsNeverRun:
    def test_shell_is_recorded_not_executed(self, tmp_path):
        """A Makefile must not be able to run a command just by being read."""
        marker = tmp_path / "ran"
        mf = write(tmp_path, "Makefile",
                   f"A = $(shell touch {marker})\n")
        plan = mkparse.read_makefile(mf)
        assert not marker.exists(), "the shell function was executed"
        assert plan.unresolved, "the shell call should be recorded"
        assert "shell" in plan.unresolved[0]

    def test_shell_assignment_is_recorded(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A != echo hi\n")
        plan = mkparse.read_makefile(mf)
        assert plan.unresolved
        assert plan.value("A") == ""


class TestIncludes:
    def test_include_is_followed(self, tmp_path):
        write(tmp_path, "config.mk", "FC = gfortran\n")
        mf = write(tmp_path, "Makefile", "include config.mk\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("FC") == "gfortran"
        assert len(plan.includes) == 1

    def test_include_glob(self, tmp_path):
        write(tmp_path, "mk/a.mk", "A = 1\n")
        write(tmp_path, "mk/b.mk", "B = 2\n")
        mf = write(tmp_path, "Makefile", "include mk/*.mk\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A") == "1"
        assert plan.value("B") == "2"

    def test_missing_include_is_noted_not_fatal(self, tmp_path):
        mf = write(tmp_path, "Makefile", "include nope.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("nope.mk" in n for n in plan.notes)

    def test_include_cycle_terminates(self, tmp_path):
        write(tmp_path, "a.mk", "include b.mk\n")
        write(tmp_path, "b.mk", "include a.mk\n")
        mf = write(tmp_path, "Makefile", "include a.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("cycle" in n for n in plan.notes)

    def test_included_variables_are_visible_to_the_parent(self, tmp_path):
        write(tmp_path, "v.mk", "SRC = a.f\n")
        mf = write(tmp_path, "Makefile", "include v.mk\nOBJ = $(SRC:.f=.o)\n")
        assert mkparse.read_makefile(mf).value("OBJ") == "a.o"


class TestRules:
    def test_prerequisites_become_sources(self, tmp_path):
        touch(tmp_path, "a.f")
        touch(tmp_path, "b.f")
        mf = write(tmp_path, "Makefile", "prog: a.f b.f\n")
        plan = mkparse.read_makefile(mf)
        names = {p.name for p in plan.sources}
        assert names == {"a.f", "b.f"}

    def test_object_prerequisite_resolves_to_its_source(self, tmp_path):
        touch(tmp_path, "a.f")
        mf = write(tmp_path, "Makefile", "prog: a.o\n")
        plan = mkparse.read_makefile(mf)
        assert [p.name for p in plan.sources] == ["a.f"]

    def test_library_prerequisite_is_recorded(self, tmp_path):
        touch(tmp_path, "libmath.a")
        mf = write(tmp_path, "Makefile", "prog: libmath.a\n")
        plan = mkparse.read_makefile(mf)
        assert [p.name for p in plan.libs] == ["libmath.a"]

    def test_missing_library_prerequisite_becomes_a_name(self, tmp_path):
        mf = write(tmp_path, "Makefile", "prog: libnope.a\n")
        plan = mkparse.read_makefile(mf)
        assert "nope" in plan.lib_names

    def test_double_colon_rule(self, tmp_path):
        touch(tmp_path, "a.f")
        mf = write(tmp_path, "Makefile", "prog:: a.f\n")
        assert [p.name for p in mkparse.read_makefile(mf).sources] == ["a.f"]


class TestRecipes:
    def test_link_flags_in_a_recipe_are_found(self, tmp_path):
        """-lfoo usually appears in the link line, not in the prerequisites."""
        mf = write(tmp_path, "Makefile",
                   "prog: a.o\n\t$(FC) -o prog a.o -lfoo -lbar\n")
        plan = mkparse.read_makefile(mf)
        assert "foo" in plan.lib_names
        assert "bar" in plan.lib_names

    def test_library_directory_in_a_recipe_is_found(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "prog: a.o\n\t$(FC) -o prog a.o -L/opt/lib -lfoo\n")
        plan = mkparse.read_makefile(mf)
        assert "/opt/lib" in plan.lib_dirs

    def test_recipe_is_not_read_as_a_declaration(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "prog: a.o\n\tFC = notavariable\n")
        plan = mkparse.read_makefile(mf)
        assert "FC" not in plan.variables


class TestRealisticMakefile:
    def test_a_full_project(self, tmp_path):
        touch(tmp_path, "src/main.f")
        touch(tmp_path, "src/spline.f")
        touch(tmp_path, "libmath/tridiag.f")
        touch(tmp_path, "libmath/libmath.a")
        write(tmp_path, "libmath/Makefile",
              "SRC = $(wildcard *.f)\n"
              "libmath.a: $(SRC:.f=.o)\n"
              "\tar rcs $@ $(SRC:.f=.o)\n")
        mf = write(tmp_path, "Makefile", """\
FC = gfortran
FFLAGS = -O2 -KPIC
SRC = $(wildcard src/*.f)
OBJ = $(SRC:.f=.o)
LIBS = -Llibmath -lmath -llapack -lm

prog: $(OBJ) libmath/libmath.a
\t$(FC) -o prog $(OBJ) $(LIBS)
""")
        plan = mkparse.read_makefile(mf)
        names = {p.name for p in plan.sources}
        assert "main.f" in names
        assert "spline.f" in names
        # The library's sources are NOT merged into this plan: libmath is a
        # separate build with its own root, so its relative paths mean
        # something different. It is recorded as a sub-makefile and scanned as
        # its own repo by callgraph.build.
        assert "tridiag.f" not in names
        assert any(p.name == "Makefile" for p in plan.submakefiles)
        assert "math" in plan.lib_names
        assert "lapack" in plan.lib_names
        assert any(d.endswith("libmath") for d in plan.lib_dirs)


class TestFindMakefile:
    def test_prefers_gnumakefile(self, tmp_path):
        write(tmp_path, "GNUmakefile", "")
        write(tmp_path, "Makefile", "")
        assert mkparse.find_makefile(tmp_path).name == "GNUmakefile"

    def test_falls_back_to_makefile(self, tmp_path):
        write(tmp_path, "Makefile", "")
        assert mkparse.find_makefile(tmp_path).name == "Makefile"

    def test_returns_none_when_absent(self, tmp_path):
        assert mkparse.find_makefile(tmp_path) is None

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(mkparse.MakeError):
            mkparse.read_makefile(tmp_path / "nope")
