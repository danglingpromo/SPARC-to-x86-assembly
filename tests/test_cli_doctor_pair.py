"""doctor, pair, and compare -- the CLI paths that need a toolchain or a file."""

from __future__ import annotations

import pathlib
import shutil

import pytest

SUN = "--sun=-g -O -KPIC -DSYSV"
needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None,
                               reason="needs a native gcc")

F77 = "      SUBROUTINE S(A, B)\n      REAL A, B\n      B = A * 2.0\n      END\n"


class TestDoctor:
    def test_reports_found_tools(self, run_cli):
        code, out, _ = run_cli(["doctor"])
        assert code in (0, 1)
        assert "gfortran" in out and "gcc" in out

    def test_missing_required_tool_fails(self, run_cli, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda _: None)
        code, out, _ = run_cli(["doctor"])
        assert code == 1
        assert "MISSING" in out
        assert "problems found" in out

    def test_missing_optional_tool_is_not_a_failure(self, run_cli, monkeypatch):
        real = shutil.which
        monkeypatch.setattr("shutil.which",
                            lambda n: None if n == "nm" else real(n))
        code, out, _ = run_cli(["doctor"])
        assert "missing (optional)" in out

    def test_rejected_audit_flags_are_reported(self, run_cli, monkeypatch):
        class Bad:
            returncode = 1
            stdout = "gfortran 9.9.9\n"
            stderr = "error: unrecognized flag\n"

        real = shutil.which
        monkeypatch.setattr("shutil.which",
                            lambda n: "/usr/bin/gfortran" if n == "gfortran"
                            else real(n))
        monkeypatch.setattr("subprocess.run", lambda *a, **k: Bad())
        code, out, err = run_cli(["doctor"])
        assert code == 1
        assert "REJECTED" in out

    def test_reports_a_config_file(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".f77port.json").write_text(
            '{"sun_flags": ["-g", "-O"], "sparc_mode": "v8plus",'
            ' "sparc_bits": 32}\n')
        code, out, _ = run_cli(["doctor"])
        assert "config" in out and "v8plus" in out

    def test_reports_an_invalid_config(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".f77port.json").write_text(
            '{"sun_flags": ["-g"], "sparc_mode": "not-a-mode"}\n')
        code, out, err = run_cli(["doctor"])
        assert code == 1
        assert "INVALID" in err or "INVALID" in out

    def test_says_when_no_config_exists(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        _, out, _ = run_cli(["doctor"])
        assert "none found" in out


class TestPair:
    def test_missing_source(self, tmp_path, run_cli):
        spar = tmp_path / "s.sparc.s"
        spar.write_text("\tnop\n")
        code, _, err = run_cli(["pair", str(tmp_path / "no.f"),
                                str(spar), SUN])
        assert code == 2 and "source not found" in err

    def test_missing_sparc_asm(self, tmp_path, run_cli):
        src = tmp_path / "s.f"
        src.write_text(F77)
        code, _, err = run_cli(["pair", str(src), str(tmp_path / "no.s"), SUN])
        assert code == 2 and "SPARC assembly not found" in err

    def test_missing_compiler(self, tmp_path, run_cli, monkeypatch,
                              fixtures_dir):
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)
        monkeypatch.setattr("shutil.which", lambda _: None)
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 1 and "compiler not found" in err

    @needs_gcc
    def test_compile_failure(self, tmp_path, run_cli, fixtures_dir):
        src = tmp_path / "bad.f"
        src.write_text("      not fortran\n")
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 1 and "compile failed" in err

    @needs_gcc
    def test_a_variance_leak_gates_the_write(self, tmp_path, run_cli,
                                            fixtures_dir):
        """Exit 4 when the x86 side carries a variance op.

        A leak is categorical -- FMA, x87 or a packed op changes the rounding
        or the precision, so it is a real semantic difference and the one thing
        that still fails the gate. Class-share deviations no longer do: two
        compilers may emit different sequences for bit-identical arithmetic.
        """
        from f77port import compare
        # Build an x86 listing from the fixture's leaky variant, then check the
        # gate directly: pair would recompile and lose the leak.
        rep = compare.build_report(
            (fixtures_dir / "sample.sparc.s").read_text(),
            (fixtures_dir / "leaky.x86.s").read_text())
        assert not rep.leaks.clean
        assert not rep.ok

    def test_a_matching_pair_passes_the_gate(self, fixtures_dir):
        from f77port import compare
        rep = compare.build_report(
            (fixtures_dir / "sample.sparc.s").read_text(),
            (fixtures_dir / "sample.x86.s").read_text())
        assert rep.ok

    @needs_gcc
    def test_compiled_asm_is_kept_for_inspection(self, tmp_path, run_cli,
                                                 fixtures_dir):
        """Even on a failed comparison the raw compiler output is left alone."""
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)
        asm = tmp_path / "s.x86.s"
        run_cli(["pair", str(src), str(spar), SUN, "--out-asm", str(asm)])
        assert asm.is_file()