"""CLI subcommands that are not covered by the assemble-and-run path.

Each test drives ``cli.main`` in-process, which is how a user runs it.
"""

from __future__ import annotations

import json
import pathlib

import pytest


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


class TestInit:
    def test_preset_writes_a_config(self, run_cli, cwd):
        code, out, _ = run_cli(["init", "--preset", "solaris9-32"])
        assert code == 0
        cfg = cwd / ".f77port.json"
        assert cfg.is_file()
        assert "wrote" in out

    def test_unknown_preset_is_refused(self, run_cli, cwd):
        code, _, err = run_cli(["init", "--preset", "nonesuch"])
        assert code == 5
        assert "unknown preset" in err

    def test_refuses_to_clobber_without_force(self, run_cli, cwd):
        (cwd / ".f77port.json").write_text("{}")
        code, _, err = run_cli(["init", "--preset", "solaris9-32"])
        assert code == 5
        assert "already exists" in err

    def test_force_overwrites(self, run_cli, cwd):
        (cwd / ".f77port.json").write_text("{ broken")
        code, _, _ = run_cli(["init", "--preset", "solaris9-32", "--force"])
        assert code == 0

    def test_sun_flags_accepted(self, run_cli, cwd):
        code, _, _ = run_cli(["init", "--sun=-g -O -KPIC -DSYSV"])
        assert code == 0
        text = (cwd / ".f77port.json").read_text()
        assert "-KPIC" in text

    def test_no_flags_and_no_tty_is_an_error(self, run_cli, cwd):
        """Nothing to do must be a clean failure, not a prompt."""
        code, _, err = run_cli(["init"])
        assert code == 5
        assert "nothing to do" in err

    @pytest.mark.parametrize("sun,expect_bits", [
        ("-g -O -KPIC -DSYSV", 32),          # no -xarch -> 32-bit
        ("-g -O -xarch=v9", 64),
    ])
    def test_sparc_word_size_derived(self, run_cli, cwd, sun, expect_bits):
        code, out, _ = run_cli(["init", f"--sun={sun}"])
        assert code == 0
        assert f"{expect_bits}-bit" in out

    def test_explicit_mode_beats_derived(self, run_cli, cwd):
        code, out, _ = run_cli(["init", "--sun=-g -O -xarch=v9",
                                "--sparc-mode", "v8"])
        assert code == 0
        assert "32-bit" in out


class TestPresets:
    def test_lists_every_preset(self, run_cli):
        from f77port.config import PRESETS
        code, out, _ = run_cli(["presets"])
        assert code == 0
        for name in PRESETS:
            assert name in out

    def test_shows_the_gfortran_mapping(self, run_cli):
        _, out, _ = run_cli(["presets"])
        assert "-ffp-contract=off" in out


class TestExplain:
    def test_lists_fp_classes(self, run_cli):
        code, out, _ = run_cli(["explain"])
        assert code == 0
        for token in ("fadd", "fmul", "fsub", "fdiv", "fsqrt"):
            assert token in out

    def test_explains_variance_classes(self, run_cli):
        _, out, _ = run_cli(["explain"])
        assert "FMA" in out or "fma" in out


class TestDoctor:
    def test_reports_the_toolchain(self, run_cli, cwd):
        code, out, _ = run_cli(["doctor"])
        assert code in (0, 1)          # 1 if a tool is missing, still a report
        assert "python" in out

    def test_reports_config_state(self, run_cli, cwd):
        run_cli(["init", "--preset", "solaris9-32"])
        code, out, _ = run_cli(["doctor"])
        assert code == 0
        assert "config" in out


class TestDecode:
    def test_valid_code_round_trips(self, run_cli):
        from f77port import compare, fingerprint as fp
        rep = compare.build_report(
            (pathlib.Path(__file__).parent / "fixtures" /
             "sample.sparc.s").read_text(),
            (pathlib.Path(__file__).parent / "fixtures" /
             "sample.x86.s").read_text())
        code = fp.encode(rep)
        rc, out, _ = run_cli(["decode", code])
        assert rc == 0
        assert "verdict=PASS" in out

    def test_json_mode(self, run_cli):
        from f77port import compare, fingerprint as fp
        fix = pathlib.Path(__file__).parent / "fixtures"
        rep = compare.build_report((fix / "sample.sparc.s").read_text(),
                                   (fix / "sample.x86.s").read_text())
        rc, out, _ = run_cli(["decode", fp.encode(rep), "--json"])
        assert rc == 0
        assert json.loads(out)["verdict"] == "PASS"

    @pytest.mark.parametrize("bad", ["", "TOOSHORT", "0" * 40])
    def test_malformed_code_rejected(self, run_cli, bad):
        rc, _, err = run_cli(["decode", bad])
        assert rc == 2
        assert "fingerprint" in err


class TestBuildLib:
    """build-lib is the last mile: verified asm must be what ships."""

    def _project(self, tmp_path, fixtures_dir):
        src = tmp_path / "src"
        src.mkdir()
        (src / "a.f").write_text(
            "      SUBROUTINE A(X)\n      REAL X\n      X = X * 2.0\n"
            "      RETURN\n      END\n")
        # A verified listing beside the Fortran: build-lib must prefer it.
        (src / "b.new.x86.s").write_text("")
        (src / "b.f").write_text("      SUBROUTINE B\n      RETURN\n      END\n")
        return src

    def test_requires_a_directory(self, run_cli, tmp_path):
        rc, _, err = run_cli(["build-lib", str(tmp_path / "nope")])
        assert rc == 2
        assert "not a directory" in err

    def test_requires_sources(self, run_cli, tmp_path):
        empty = tmp_path / "src"
        empty.mkdir()
        # 5 is the configuration error (no flags, no TTY) and wins over the
        # "no sources" check, so pass flags to reach the latter.
        rc, _, err = run_cli(["build-lib", str(empty), "--sun=-g -O"])
        assert rc == 2
        assert "no Fortran or C sources" in err

    def test_builds_an_archive(self, run_cli, tmp_path):
        src = self._project(tmp_path, None)
        rc, out, err = run_cli(["build-lib", str(src), "--sun=-g -O"])
        assert rc == 0, out + err
        assert (src / "libf77port.a").is_file()
        assert "a.f" in out

    def test_reports_explicit_output_path(self, run_cli, tmp_path):
        src = self._project(tmp_path, None)
        out_lib = tmp_path / "mylib.a"
        rc, out, _ = run_cli(["build-lib", str(src), "--sun=-g -O",
                              "--output", str(out_lib)])
        assert rc == 0
        assert out_lib.is_file()

class TestImprove:
    """One command for the whole chain, with every filename derived."""

    def _set(self, tmp_path, fixtures_dir):
        d = tmp_path / "w"
        d.mkdir()
        (d / "t.sparc.f").write_text((fixtures_dir / "trouble_sub.f").read_text())
        (d / "t.sparc.s").write_text((fixtures_dir / "sample.sparc.s").read_text())
        (d / "t.x86.s").write_text((fixtures_dir / "sample.x86.s").read_text())
        return d

    def test_requires_a_directory(self, run_cli, tmp_path):
        code, _, err = run_cli(["improve", str(tmp_path / "no"), "t",
                                "--sun=-g -O"])
        assert code == 2 and "not a directory" in err

    def test_stages_the_name_build_lib_looks_for(self, run_cli, tmp_path,
                                                fixtures_dir):
        d = self._set(tmp_path, fixtures_dir)
        code, out, err = run_cli(["improve", str(d), "t", "--sun=-g -O"])
        assert code in (0, 3), out + err
        assert (d / "t.new.x86.s").is_file()

    def test_reports_the_numeric_status_when_there_is_no_reference(
            self, run_cli, tmp_path, fixtures_dir):
        d = self._set(tmp_path, fixtures_dir)
        _, out, _ = run_cli(["improve", str(d), "t", "--sun=-g -O"])
        assert "numeric" in out

    def test_names_the_next_command(self, run_cli, tmp_path, fixtures_dir):
        d = self._set(tmp_path, fixtures_dir)
        _, out, _ = run_cli(["improve", str(d), "t", "--sun=-g -O"])
        assert "build-lib" in out


class TestDialectCommand:
    """Say whether a listing is SPARC or x86-64 before comparing anything.

    A file named .sparc.s that is actually x86 makes every ratio meaningless,
    and the report then blames the arithmetic. Naming the dialect first turns a
    long detour into a one-line answer.
    """

    def test_sparc_listing(self, fixtures_dir, run_cli):
        code, out, _ = run_cli(["dialect", str(fixtures_dir / "sample.sparc.s")])
        assert code == 0
        assert "sparc" in out
        assert "x86   registers: 0" in out

    def test_x86_listing(self, fixtures_dir, run_cli):
        code, out, _ = run_cli(["dialect", str(fixtures_dir / "sample.x86.s")])
        assert code == 0
        assert "x86" in out
        assert "sparc registers: 0" in out

    def test_fortran_source_is_not_a_listing(self, fixtures_dir, run_cli):
        code, out, _ = run_cli(["dialect", str(fixtures_dir / "trouble_sub.f")])
        assert code == 2
        assert "not a listing (Fortran source)" in out

    def test_missing_file_is_an_error(self, tmp_path, run_cli):
        code, _, err = run_cli(["dialect", str(tmp_path / "nope.s")])
        assert code == 2
        assert "file not found" in err

    def test_empty_file_is_an_error(self, tmp_path, run_cli):
        p = tmp_path / "empty.s"
        p.write_text("")
        code, _, err = run_cli(["dialect", str(p)])
        assert code == 2
        assert "empty file" in err

    def test_json(self, fixtures_dir, run_cli):
        import json
        code, out, _ = run_cli(["dialect", str(fixtures_dir / "sample.sparc.s"),
                                "--json"])
        assert code == 0
        doc = json.loads(out)
        assert doc["dialect"] == "sparc"
        assert doc["x86_registers"] == 0
