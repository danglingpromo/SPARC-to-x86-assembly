"""Branches of the Makefile reader that a normal project does not reach.

These are the defensive paths: a function make has that a project rarely uses,
a malformed line, a sub-make that cannot be found. They exist so the reader
degrades to a note instead of an exception, and they are tested so that
degradation stays true.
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


class TestMoreFunctions:
    def test_dir(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(dir src/a.f b.f)\n")
        assert mkparse.read_makefile(mf).value("P") == "src/ ./"

    def test_suffix(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(suffix a.f b.c)\n")
        assert mkparse.read_makefile(mf).value("P") == ".f .c"

    def test_call(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "fn = $(1)/$(2)\nP = $(call fn,a,b)\n")
        assert mkparse.read_makefile(mf).value("P") == "a/b"

    def test_value(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x\nP = $(value A)\n")
        assert mkparse.read_makefile(mf).value("P") == "x"

    def test_origin(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(origin A)\n")
        assert mkparse.read_makefile(mf).value("P") == "file"

    def test_unknown_function_is_recorded(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(nosuchfunc a,b)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.unresolved
        assert "nosuchfunc" in plan.unresolved[0]

    def test_word_out_of_range(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(word 9,a b)\n")
        assert mkparse.read_makefile(mf).value("P") == ""

    def test_word_with_bad_index(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(word x,a b)\n")
        assert mkparse.read_makefile(mf).value("P") == ""

    def test_firstword_of_nothing(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(firstword )\n")
        assert mkparse.read_makefile(mf).value("P") == ""

    def test_lastword_of_nothing(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(lastword )\n")
        assert mkparse.read_makefile(mf).value("P") == ""

    def test_unbalanced_function_is_left_alone(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(wildcard a\n")
        plan = mkparse.read_makefile(mf)
        assert "$(wildcard" in plan.value("P")

    def test_foreach_restores_the_variable(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "d = keep\nP = $(foreach d,a b,$(d))\nQ = $(d)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("Q") == "keep"

    def test_foreach_without_a_previous_value(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(foreach z,a b,$(z))\n")
        plan = mkparse.read_makefile(mf)
        assert "z" not in plan.variables


class TestPatsubstEdges:
    def test_no_percent_is_an_exact_match(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(patsubst a,b,a c)\n")
        assert mkparse.read_makefile(mf).value("P") == "b c"

    def test_replacement_without_percent(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(patsubst %.f,fixed,a.f)\n")
        assert mkparse.read_makefile(mf).value("P") == "fixed"

    def test_glob_match_without_percent(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(filter a,a b)\n")
        assert mkparse.read_makefile(mf).value("P") == "a"


class TestMalformedInput:
    def test_a_line_that_is_not_a_rule_or_assignment_is_skipped(self, tmp_path):
        mf = write(tmp_path, "Makefile", "just some words\nA = 1\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A") == "1"

    def test_include_with_a_variable_is_unresolved(self, tmp_path):
        mf = write(tmp_path, "Makefile", "include $(NOPE).mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("include" in u for u in plan.unresolved)

    def test_include_nesting_too_deep(self, tmp_path):
        for i in range(mkparse.MAX_INCLUDE_DEPTH + 3):
            write(tmp_path, f"m{i}.mk", f"include m{i + 1}.mk\n")
        write(tmp_path, f"m{mkparse.MAX_INCLUDE_DEPTH + 3}.mk", "A = 1\n")
        mf = write(tmp_path, "Makefile", "include m0.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("too deep" in n for n in plan.notes)

    def test_unreadable_makefile_raises(self, tmp_path):
        p = tmp_path / "Makefile"
        p.mkdir()
        with pytest.raises(mkparse.MakeError):
            mkparse.read_makefile(p)


class TestSubMake:
    def test_make_dash_c_is_followed(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile",
                   "prog:\n\t$(MAKE) -C lib\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)

    def test_make_long_directory_option(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile",
                   "prog:\n\t$(MAKE) --directory=lib\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)

    def test_make_with_explicit_makefile(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/custom.mk", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile",
                   "prog:\n\t$(MAKE) -C lib -f custom.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "custom.mk" for p in plan.submakefiles)

    def test_missing_submake_directory_is_noted(self, tmp_path):
        mf = write(tmp_path, "Makefile", "prog:\n\t$(MAKE) -C nope\n")
        plan = mkparse.read_makefile(mf)
        assert any("sub-make directory" in n for n in plan.notes)

    def test_submake_without_a_makefile_is_noted(self, tmp_path):
        (tmp_path / "lib").mkdir()
        mf = write(tmp_path, "Makefile", "prog:\n\t$(MAKE) -C lib\n")
        plan = mkparse.read_makefile(mf)
        assert any("no makefile" in n for n in plan.notes)

    def test_recipe_without_make_is_ignored(self, tmp_path):
        mf = write(tmp_path, "Makefile", "prog:\n\tgcc -o prog a.c\n")
        plan = mkparse.read_makefile(mf)
        assert not any("sub-make" in n for n in plan.notes)


class TestLibraryMakefile:
    def test_library_prerequisite_makefile_is_followed(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile", "prog: lib/libx.a\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)

    def test_library_without_a_makefile_is_skipped(self, tmp_path):
        (tmp_path / "lib").mkdir()
        mf = write(tmp_path, "Makefile", "prog: lib/libx.a\n")
        plan = mkparse.read_makefile(mf)
        assert plan.sources == []


class TestDescribe:
    def test_describe_lists_the_counts(self, tmp_path):
        touch(tmp_path, "a.f")
        mf = write(tmp_path, "Makefile", "prog: a.f\n\tgcc -lfoo\n")
        text = mkparse.read_makefile(mf).describe()
        assert "sources : 1" in text
        assert "-l      : foo" in text

    def test_describe_mentions_unresolved(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = $(shell echo hi)\n")
        assert "unresolved" in mkparse.read_makefile(mf).describe()


class TestPrereqClassification:
    def test_unknown_suffix_is_ignored(self, tmp_path):
        touch(tmp_path, "a.txt")
        mf = write(tmp_path, "Makefile", "prog: a.txt\n")
        assert mkparse.read_makefile(mf).sources == []

    def test_missing_source_is_noted(self, tmp_path):
        mf = write(tmp_path, "Makefile", "prog: nope.f\n")
        plan = mkparse.read_makefile(mf)
        assert any("source not found" in n for n in plan.notes)

    def test_shared_object_prerequisite(self, tmp_path):
        touch(tmp_path, "libx.so")
        mf = write(tmp_path, "Makefile", "prog: libx.so\n")
        assert [p.name for p in mkparse.read_makefile(mf).libs] == ["libx.so"]

    def test_object_without_a_source_is_ignored(self, tmp_path):
        mf = write(tmp_path, "Makefile", "prog: ghost.o\n")
        assert mkparse.read_makefile(mf).sources == []
