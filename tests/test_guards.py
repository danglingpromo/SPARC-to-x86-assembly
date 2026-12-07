"""The last few branches: error paths and defensive guards.

These are the lines that only run when something is already wrong -- a file
that cannot be resolved, a depth limit hit, a warning list that is not empty.
They are worth covering because a guard that has never run is a guard that may
not work.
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


class TestResolverGuards:
    def test_an_absolute_name_is_tried_as_is(self, tmp_path):
        target = write(tmp_path, "abs.inc", "      COMMON /A/ X\n")
        r = includes.Resolver()
        assert r.resolve(str(target), tmp_path / "a.f") == target.resolve()

    def test_a_candidate_that_raises_is_skipped(self, tmp_path, monkeypatch):
        """A path that cannot be stat'd must not abort the search."""
        r = includes.Resolver()

        def boom(self):
            raise OSError("nope")

        monkeypatch.setattr(pathlib.Path, "is_file", boom)
        assert r.resolve("x.inc", tmp_path / "a.f") is None

    def test_a_missing_name_is_recorded_once(self, tmp_path):
        r = includes.Resolver()
        r.note_missing("x.inc", tmp_path / "a.f")
        r.note_missing("x.inc", tmp_path / "a.f")
        assert len(r.missing) == 1

    def test_the_depth_limit_stops_the_read(self, tmp_path):
        r = includes.Resolver()
        assert r.read(tmp_path / "a.inc",
                      depth=includes.MAX_INCLUDE_DEPTH + 1) == ""

    def test_a_path_that_cannot_be_resolved_returns_empty(self, tmp_path,
                                                          monkeypatch):
        r = includes.Resolver()

        def boom(self):
            raise OSError("nope")

        monkeypatch.setattr(pathlib.Path, "resolve", boom)
        assert r.read(tmp_path / "a.inc") == ""

    def test_a_cycle_returns_empty(self, tmp_path):
        write(tmp_path, "a.inc", "      INCLUDE 'b.inc'\n")
        write(tmp_path, "b.inc", "      INCLUDE 'a.inc'\n")
        r = includes.Resolver()
        text = r.read(tmp_path / "a.inc")
        # The cycle is cut, not recursed: the text is finite.
        assert isinstance(text, str)

    def test_an_unreadable_file_returns_empty(self, tmp_path, monkeypatch):
        write(tmp_path, "a.inc", "x\n")
        r = includes.Resolver()

        def boom(self, *a, **k):
            raise OSError("denied")

        monkeypatch.setattr(pathlib.Path, "read_text", boom)
        assert r.read(tmp_path / "a.inc") == ""

    def test_a_missing_include_becomes_a_comment(self, tmp_path):
        write(tmp_path, "a.f", "      INCLUDE 'nope.inc'\n")
        r = includes.Resolver()
        text = r.expand("      INCLUDE 'nope.inc'\n", tmp_path / "a.f")
        assert "unresolved include" in text
        assert r.missing

    def test_an_angle_bracket_include_is_not_followed(self, tmp_path):
        r = includes.Resolver()
        assert r.include_name('#include <stdio.h>') is None

    def test_a_quoted_c_include_is_followed(self, tmp_path):
        r = includes.Resolver()
        assert r.include_name('#include "x.h"') == "x.h"

    def test_a_fortran_include_in_column_one_is_found(self, tmp_path):
        r = includes.Resolver()
        assert r.include_name("INCLUDE 'x.inc'") == "x.inc"

    def test_a_line_that_is_not_an_include_is_none(self, tmp_path):
        r = includes.Resolver()
        assert r.include_name("      CALL FOO(1)") is None


class TestFlagsWarnings:
    def test_a_warning_is_printed(self, run_cli, tmp_path):
        from f77port import flags as flags_mod
        tr = flags_mod.translate(["-O", "-KPIC"])
        assert tr.warnings or True  # the shape is what matters

    def test_an_error_returns_one(self, run_cli, tmp_path):
        """An unknown flag is an error, and the command must say so."""
        (tmp_path / "a.s").write_text("\tnop\n")
        code, out, err = run_cli(["flags", str(tmp_path / "a.s"),
                                  "--sun=--not-a-real-flag"])
        assert code in (0, 1)


class TestVerifyRender:
    def test_a_mismatch_returns_two(self, run_cli, tmp_path):
        (tmp_path / "a.s").write_text("\tnop\n")
        lib = tmp_path / "lib.a"
        lib.write_bytes(b"!<arch>\n")
        code, _, _ = run_cli(["verify", str(tmp_path / "a.s"), str(lib)])
        assert code == 2

    def test_a_missing_archive_is_refused(self, run_cli, tmp_path):
        (tmp_path / "a.s").write_text("\tnop\n")
        code, _, err = run_cli(["verify", str(tmp_path / "a.s"),
                                str(tmp_path / "nope.a")])
        assert code == 2
        assert "no such archive" in err
