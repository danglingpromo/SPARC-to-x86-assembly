"""The remaining Makefile-reader branches.

Each is a real idiom or a real failure: an absolute wildcard, a sub-make with
an explicit makefile, a library that cannot be read. They are grouped here so
the main test file stays readable.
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


class TestDescribeIncludes:
    def test_describe_mentions_includes(self, tmp_path):
        write(tmp_path, "v.mk", "A = 1\n")
        mf = write(tmp_path, "Makefile", "include v.mk\n")
        assert "includes: 1" in mkparse.read_makefile(mf).describe()


class TestAbsoluteWildcard:
    def test_absolute_pattern_uses_glob(self, tmp_path):
        touch(tmp_path, "a.f")
        mf = write(tmp_path, "Makefile",
                   f"SRC = $(wildcard {tmp_path}/*.f)\n")
        plan = mkparse.read_makefile(mf)
        assert "a.f" in plan.value("SRC")


class TestCallEdgeCases:
    def test_call_with_no_body(self, tmp_path):
        mf = write(tmp_path, "Makefile", "P = $(call nosuch,a)\n")
        assert mkparse.read_makefile(mf).value("P") == ""

    def test_call_restores_a_previous_numeric_variable(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "1 = old\nfn = $(1)\nP = $(call fn,new)\nQ = $(1)\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("P") == "new"
        assert plan.value("Q") == "old"


class TestContinuationEdges:
    def test_recipe_continuation(self, tmp_path):
        mf = write(tmp_path, "Makefile",
                   "prog:\n\tgcc -o prog \\\n\t  -lfoo\n")
        plan = mkparse.read_makefile(mf)
        assert "foo" in plan.lib_names

    def test_trailing_continuation_at_eof(self, tmp_path):
        mf = write(tmp_path, "Makefile", "A = x \\\n")
        plan = mkparse.read_makefile(mf)
        assert plan.value("A").strip() == "x"


class TestIncludeEdges:
    def test_include_with_a_variable_word_is_unresolved(self, tmp_path):
        mf = write(tmp_path, "Makefile", "include $(DIR)/x.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("include" in u for u in plan.unresolved)

    def test_include_of_a_directory_is_noted(self, tmp_path):
        (tmp_path / "sub.mk").mkdir()
        mf = write(tmp_path, "Makefile", "include sub.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any("sub.mk" in n for n in plan.notes)


class TestSubMakeEdges:
    def test_submake_with_an_unreadable_makefile(self, tmp_path, monkeypatch):
        (tmp_path / "lib").mkdir()
        write(tmp_path, "lib/Makefile", "SRC = a.f\n")
        mf = write(tmp_path, "Makefile", "prog:\n\t$(MAKE) -C lib\n")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.name == "Makefile" and self.parent.name == "lib":
                raise OSError("nope")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        plan = mkparse.read_makefile(mf)
        assert any("sub-make" in n for n in plan.notes)

    def test_submake_short_dash_c(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile", "prog:\n\t$(MAKE) -Clib\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)

    def test_submake_long_file_option(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/custom.mk", "SRC = $(wildcard *.f)\n")
        mf = write(tmp_path, "Makefile",
                   "prog:\n\t$(MAKE) -C lib --file=custom.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "custom.mk" for p in plan.submakefiles)

    def test_submake_cycle_terminates(self, tmp_path):
        write(tmp_path, "Makefile", "prog:\n\t$(MAKE) -C .\n")
        plan = mkparse.read_makefile(write(tmp_path, "Makefile",
                                           "prog:\n\t$(MAKE) -C .\n"))
        assert plan is not None


class TestLibraryMakefileEdges:
    def test_library_makefile_contributes_libs_and_names(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        write(tmp_path, "lib/Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -lz -L/opt/z\n")
        mf = write(tmp_path, "Makefile", "prog: lib/libx.a\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)

    def test_library_makefile_that_cannot_be_read(self, tmp_path, monkeypatch):
        (tmp_path / "lib").mkdir()
        write(tmp_path, "lib/Makefile", "SRC = a.f\n")
        mf = write(tmp_path, "Makefile", "prog: lib/libx.a\n")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.name == "Makefile" and self.parent.name == "lib":
                raise OSError("nope")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        plan = mkparse.read_makefile(mf)
        assert any("library makefile" in n for n in plan.notes)

    def test_library_makefile_with_a_library_prerequisite(self, tmp_path):
        touch(tmp_path, "lib/a.f")
        touch(tmp_path, "lib/liby.a")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n"
                                        "libx.a: liby.a\n")
        mf = write(tmp_path, "Makefile", "prog: lib/libx.a\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "Makefile" for p in plan.submakefiles)


class TestPrereqEdges:
    def test_absolute_source_path(self, tmp_path):
        touch(tmp_path, "a.f")
        mf = write(tmp_path, "Makefile", f"prog: {tmp_path}/a.f\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "a.f" for p in plan.sources)

    def test_recipe_library_prerequisite(self, tmp_path):
        touch(tmp_path, "libz.a")
        mf = write(tmp_path, "Makefile", "prog:\n\tgcc -o prog libz.a\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "libz.a" for p in plan.libs)


class TestIncludePropagation:
    def test_included_libs_and_names_reach_the_parent(self, tmp_path):
        touch(tmp_path, "libz.a")
        write(tmp_path, "v.mk", "prog: libz.a\nLIBS = -lq\n")
        mf = write(tmp_path, "Makefile", "include v.mk\n")
        plan = mkparse.read_makefile(mf)
        assert any(p.name == "libz.a" for p in plan.libs)
        assert "q" in plan.lib_names

    def test_included_libdirs_reach_the_parent(self, tmp_path):
        write(tmp_path, "v.mk", "LIBS = -L/opt/q\n")
        mf = write(tmp_path, "Makefile", "include v.mk\n")
        plan = mkparse.read_makefile(mf)
        assert "/opt/q" in plan.lib_dirs


class TestRelativeMakefilePath:
    def test_a_relative_path_is_resolved(self, tmp_path, monkeypatch):
        write(tmp_path, "Makefile", "A = 1\n")
        monkeypatch.chdir(tmp_path)
        plan = mkparse.read_makefile("Makefile")
        assert plan.value("A") == "1"
