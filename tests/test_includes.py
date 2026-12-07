"""Include resolution: the .inc and .h files a project shares.

A Fortran 77 project keeps its global declarations in ``.inc`` files and its
shared prototypes in ``.h`` files. A ``CALL`` written inside one is a call the
program makes, and a routine whose calls all live in an include looked like a
leaf -- which is the "unresolved calls" symptom this exists to fix.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import includes


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


class TestIncludeName:
    @pytest.mark.parametrize("line,expected", [
        ("      INCLUDE 'params.inc'", "params.inc"),
        ('      INCLUDE "params.inc"', "params.inc"),
        ("include 'a.inc'", "a.inc"),
        ("INCLUDE 'sub/dir/a.inc'", "sub/dir/a.inc"),
        ('#include "local.h"', "local.h"),
        ('  #  include "local.h"', "local.h"),
    ])
    def test_a_name_is_extracted(self, line, expected):
        assert includes.Resolver.include_name(line) == expected

    @pytest.mark.parametrize("line", [
        "      CALL SPLINE(1)",
        "#include <stdio.h>",
        "C     INCLUDE 'commented.inc'",
        "",
    ])
    def test_a_non_include_is_none(self, line):
        assert includes.Resolver.include_name(line) is None


class TestResolution:
    def test_beside_the_including_file(self, tmp_path):
        write(tmp_path, "src/a.inc", "")
        r = includes.Resolver()
        assert r.resolve("a.inc", tmp_path / "src/main.f") == (
            tmp_path / "src/a.inc").resolve()

    def test_in_a_search_dir(self, tmp_path):
        write(tmp_path, "include/a.inc", "")
        r = includes.Resolver(search_dirs=[tmp_path / "include"])
        assert r.resolve("a.inc", tmp_path / "src/main.f") == (
            tmp_path / "include/a.inc").resolve()

    def test_beside_wins_over_a_search_dir(self, tmp_path):
        write(tmp_path, "src/a.inc", "local")
        write(tmp_path, "include/a.inc", "shared")
        r = includes.Resolver(search_dirs=[tmp_path / "include"])
        got = r.resolve("a.inc", tmp_path / "src/main.f")
        assert got.read_text() == "local"

    def test_the_root_is_the_last_resort(self, tmp_path):
        write(tmp_path, "a.inc", "")
        r = includes.Resolver(root=tmp_path)
        assert r.resolve("a.inc", tmp_path / "src/main.f") == (
            tmp_path / "a.inc").resolve()

    def test_an_absolute_name_is_used_as_is(self, tmp_path):
        p = write(tmp_path, "a.inc", "")
        r = includes.Resolver()
        assert r.resolve(str(p), tmp_path / "main.f") == p.resolve()

    def test_a_missing_name_is_none(self, tmp_path):
        assert includes.Resolver().resolve("nope.inc", tmp_path / "a.f") is None


class TestExpansion:
    def test_an_include_is_replaced_by_its_contents(self, tmp_path):
        write(tmp_path, "a.inc", "      CALL SPLINE(1)")
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'a.inc'\n", tmp_path / "main.f")
        assert "CALL SPLINE" in text
        assert "INCLUDE" not in text

    def test_a_nested_include_is_expanded(self, tmp_path):
        write(tmp_path, "a.inc", "      INCLUDE 'b.inc'")
        write(tmp_path, "b.inc", "      CALL DEEP(1)")
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'a.inc'\n", tmp_path / "main.f")
        assert "CALL DEEP" in text

    def test_a_cycle_terminates(self, tmp_path):
        write(tmp_path, "a.inc", "      INCLUDE 'b.inc'")
        write(tmp_path, "b.inc", "      INCLUDE 'a.inc'")
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'a.inc'\n", tmp_path / "main.f")
        assert isinstance(text, str)

    def test_a_missing_include_is_recorded(self, tmp_path):
        r = includes.Resolver()
        r.expand("      INCLUDE 'nope.inc'\n", tmp_path / "main.f")
        assert r.missing
        assert r.missing[0][0] == "nope.inc"

    def test_a_missing_include_becomes_a_comment(self, tmp_path):
        """The scanner must not read the include name as a statement."""
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'nope.inc'\n", tmp_path / "main.f")
        assert "unresolved include" in text
        assert "CALL" not in text

    def test_a_system_include_is_not_followed(self, tmp_path):
        r = includes.Resolver()
        text = r.expand("#include <stdio.h>\n", tmp_path / "a.c")
        assert "#include <stdio.h>" in text
        assert not r.missing

    def test_depth_is_bounded(self, tmp_path):
        for i in range(includes.MAX_INCLUDE_DEPTH + 5):
            write(tmp_path, f"m{i}.inc", f"      INCLUDE 'm{i + 1}.inc'")
        write(tmp_path, f"m{includes.MAX_INCLUDE_DEPTH + 5}.inc", "      END")
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'm0.inc'\n", tmp_path / "main.f")
        assert isinstance(text, str)

    def test_an_unreadable_include_is_skipped(self, tmp_path, monkeypatch):
        write(tmp_path, "a.inc", "x")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.name == "a.inc":
                raise OSError("nope")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        r = includes.Resolver()
        assert r.expand("      INCLUDE 'a.inc'\n", tmp_path / "main.f") == ""


class TestIncludeSuffixes:
    @pytest.mark.parametrize("name", ["a.inc", "a.h", "a.hpp", "a.hh", "a.def"])
    def test_an_include_suffix_is_listed(self, name):
        assert pathlib.Path(name).suffix in includes.INCLUDE_SUFFIXES

    @pytest.mark.parametrize("name", ["a.f", "a.c", "a.f90", "a.txt"])
    def test_a_source_suffix_is_not(self, name):
        assert pathlib.Path(name).suffix not in includes.INCLUDE_SUFFIXES
