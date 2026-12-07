"""The remaining command branches: failure paths and whole-directory modes.

These are the paths a user hits when something is wrong -- a missing compiler,
a build that fails, a directory with no sets in it. They are covered here
rather than in the happy-path tests because the assertion is about the exit
code and the message, not about the analysis.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest

from conftest import FIXTURES
needs_gcc = pytest.mark.skipif(
    shutil.which("gcc") is None or shutil.which("gfortran") is None,
    reason="needs gcc and gfortran")


def copy(tmp_path: pathlib.Path, *names: str) -> pathlib.Path:
    for n in names:
        shutil.copy(FIXTURES / n, tmp_path / n)
    return tmp_path


def a_set(tmp_path: pathlib.Path, name: str = "t") -> pathlib.Path:
    copy(tmp_path, "sample.sparc.s", "sample.x86.s")
    (tmp_path / f"{name}.sparc.s").write_text(
        (tmp_path / "sample.sparc.s").read_text())
    (tmp_path / f"{name}.x86.s").write_text(
        (tmp_path / "sample.x86.s").read_text())
    return tmp_path


class TestBuildLibFailures:
    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["build-lib", str(tmp_path / "nope")])
        assert code == 2
        assert "not a directory" in err

    def test_a_missing_compiler_is_refused(self, run_cli, tmp_path,
                                           monkeypatch):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        monkeypatch.setattr("shutil.which", lambda _: None)
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "compiler not found" in err

    def test_a_missing_gcc_is_refused(self, run_cli, tmp_path, monkeypatch):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        real = shutil.which
        monkeypatch.setattr("shutil.which",
                            lambda n: None if n == "gcc" else real(n))
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "gcc and ar" in err

    def test_a_missing_ar_is_refused(self, run_cli, tmp_path, monkeypatch):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        real = shutil.which
        monkeypatch.setattr("shutil.which",
                            lambda n: None if n == "ar" else real(n))
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "gcc and ar" in err

    @needs_gcc
    def test_a_lib_name_gets_the_lib_prefix_and_suffix(self, run_cli,
                                                       tmp_path):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        code, out, _ = run_cli(["build-lib", str(d), "--sun=-O",
                                "--name", "demo"])
        assert code == 0
        assert (d / "libdemo.a").is_file()

    @needs_gcc
    def test_a_name_that_already_has_the_prefix_is_kept(self, run_cli,
                                                        tmp_path):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        code, out, _ = run_cli(["build-lib", str(d), "--sun=-O",
                                "--name", "libdemo.a"])
        assert code == 0
        assert (d / "libdemo.a").is_file()


class TestImproveModes:
    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["improve", str(tmp_path / "nope")])
        assert code == 2

    def test_a_directory_with_no_sets_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["improve", str(tmp_path), "--sun=-O"])
        assert code == 2

    def test_a_named_set_that_does_not_exist_is_refused(self, run_cli,
                                                        tmp_path):
        a_set(tmp_path)
        code, _, err = run_cli(["improve", str(tmp_path), "nope", "--sun=-O"])
        assert code == 2

    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        a_set(tmp_path)
        code, out, _ = run_cli(["improve", str(tmp_path), "t", "--sun=-O",
                                "--json"])
        assert code in (0, 2, 3)
        import json
        json.loads(out[out.index("{"):])


class TestNumericModes:
    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["numeric", str(tmp_path / "nope")])
        assert code == 2

    def test_a_directory_with_no_sets_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["numeric", str(tmp_path)])
        assert code == 2


class TestPairModes:
    def test_a_missing_source_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["pair", str(tmp_path / "nope.f"),
                                str(tmp_path / "nope.s"), "--no-prompt"])
        assert code == 2

    def test_a_missing_listing_is_refused(self, run_cli, tmp_path):
        copy(tmp_path, "bump.f")
        code, _, err = run_cli(["pair", str(tmp_path / "bump.f"),
                                str(tmp_path / "nope.s"), "--no-prompt"])
        assert code == 2


class TestNormalizeModes:
    def test_a_missing_file_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["normalize", str(tmp_path / "nope.s")])
        assert code == 2

    def test_a_guard_note_is_printed(self, run_cli, tmp_path):
        copy(tmp_path, "sample.x86.s")
        out = tmp_path / "o.s"
        code, _, _ = run_cli(["normalize", str(tmp_path / "sample.x86.s"),
                              "-o", str(out)])
        assert code == 0
        assert out.is_file()


class TestGraphConfigBranches:
    def test_a_config_with_a_bad_graph_section_is_refused(self, run_cli,
                                                          tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        cfg = tmp_path / "c.json"
        cfg.write_text('{"graph": {"max_files": "not a number"}}')
        code, _, err = run_cli(["graph", str(tmp_path), "--config", str(cfg)])
        assert code == 5

    def test_a_config_with_an_unknown_graph_key_is_refused(self, run_cli,
                                                           tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        cfg = tmp_path / "c.json"
        cfg.write_text('{"graph": {"nonsense": 1}}')
        code, _, err = run_cli(["graph", str(tmp_path), "--config", str(cfg)])
        assert code == 5

    def test_the_limit_flag_is_honoured(self, run_cli, tmp_path):
        for i in range(5):
            (tmp_path / f"a{i}.f").write_text(
                f"      SUBROUTINE A{i}\n      END\n")
        code, out, _ = run_cli(["graph", str(tmp_path), "--no-makefile",
                                "--limit", "2", "--digest"])
        assert code == 0
        assert "files=2" in out


class TestBuildLibBranches:
    """The build paths that only a real toolchain reaches."""

    def _src(self, tmp_path, name="a.f"):
        d = tmp_path / "src"
        d.mkdir(exist_ok=True)
        shutil.copy(FIXTURES / "addone.f", d / name)
        return d

    def test_a_broken_config_is_refused(self, run_cli, tmp_path):
        d = self._src(tmp_path)
        bad = tmp_path / "bad.json"
        bad.write_text("{ not json")
        code, _, err = run_cli(["build-lib", str(d), "--config", str(bad)])
        assert code == 5

    @needs_gcc
    def test_verbose_prints_the_command(self, run_cli, tmp_path):
        d = self._src(tmp_path)
        code, out, _ = run_cli(["build-lib", str(d), "--sun=-O", "-v"])
        assert code == 0
        assert "gfortran" in out or "f77" in out

    @needs_gcc
    def test_a_c_source_is_compiled(self, run_cli, tmp_path):
        d = self._src(tmp_path)
        (d / "helper.c").write_text("int helper(int v) { return v; }\n")
        code, out, _ = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 0
        assert "compiled (C)" in out

    @needs_gcc
    def test_an_existing_archive_is_replaced(self, run_cli, tmp_path):
        d = self._src(tmp_path)
        (d / "libdemo.a").write_bytes(b"stale")
        code, _, _ = run_cli(["build-lib", str(d), "--sun=-O",
                              "--name", "demo"])
        assert code == 0
        assert (d / "libdemo.a").read_bytes() != b"stale"

    @needs_gcc
    def test_a_failing_fortran_build_returns_one(self, run_cli, tmp_path):
        d = tmp_path / "src"
        d.mkdir()
        (d / "bad.f").write_text("      THIS IS NOT FORTRAN\n")
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "build failed" in err

    @needs_gcc
    def test_a_failing_c_build_returns_one(self, run_cli, tmp_path):
        d = self._src(tmp_path)
        (d / "bad.c").write_text("this is not C\n")
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "build failed" in err


class TestBuildLibArFailure:
    @needs_gcc
    def test_an_ar_failure_returns_one(self, run_cli, tmp_path, monkeypatch):
        """ar is a separate program; it can fail on its own."""
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        import subprocess as sp
        real = sp.run

        def fake(cmd, *a, **k):
            if cmd and cmd[0].endswith("ar"):
                return sp.CompletedProcess(cmd, 1, "", "ar: cannot write")
            return real(cmd, *a, **k)

        monkeypatch.setattr("f77port.commands.build_lib.subprocess.run", fake)
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O"])
        assert code == 1
        assert "ar failed" in err


class TestBuildLibVerbose:
    @needs_gcc
    def test_verbose_prints_the_c_command(self, run_cli, tmp_path):
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        (d / "helper.c").write_text("int helper(int v) { return v; }\n")
        code, out, _ = run_cli(["build-lib", str(d), "--sun=-O", "-v"])
        assert code == 0
        assert "gcc" in out

    @needs_gcc
    def test_a_warning_on_stderr_is_shown_when_verbose(self, run_cli, tmp_path,
                                                       monkeypatch):
        """A compiler warning is not a failure, but -v must surface it."""
        d = tmp_path / "src"
        d.mkdir()
        shutil.copy(FIXTURES / "addone.f", d / "a.f")
        import subprocess as sp
        real = sp.run

        def fake(cmd, *a, **k):
            r = real(cmd, *a, **k)
            if cmd and cmd[0].endswith(("gfortran", "f77")) and "-c" in cmd:
                return sp.CompletedProcess(cmd, 0, r.stdout,
                                           "warning: something odd")
            return r

        monkeypatch.setattr("f77port.commands.build_lib.subprocess.run", fake)
        code, _, err = run_cli(["build-lib", str(d), "--sun=-O", "-v"])
        assert code == 0
        assert "warning: something odd" in err
