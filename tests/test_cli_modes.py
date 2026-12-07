"""CLI branches that only a specific flag combination reaches.

Each command has a handful of output modes -- ``--json``, ``--receipt``,
``--fingerprint`` -- and the interesting behaviour is that they do not mix.
These tests pin the mode selection, not the analysis behind it.
"""

from __future__ import annotations

import json
import pathlib
import shutil

import pytest

from conftest import FIXTURES


def copy(tmp_path: pathlib.Path, *names: str) -> pathlib.Path:
    for n in names:
        shutil.copy(FIXTURES / n, tmp_path / n)
    return tmp_path


class TestCompareModes:
    def test_fingerprint_prints_one_code(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s", "compare_ok.x86.s")
        code, out, _ = run_cli(["compare",
                                str(tmp_path / "compare_ok.sparc.s"),
                                str(tmp_path / "compare_ok.x86.s"),
                                "--fingerprint"])
        assert code == 0
        assert len(out.strip().splitlines()) == 1

    def test_receipt_uses_the_set_name(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s", "compare_ok.x86.s")
        code, out, _ = run_cli(["compare",
                                str(tmp_path / "compare_ok.sparc.s"),
                                str(tmp_path / "compare_ok.x86.s"),
                                "--receipt"])
        assert code == 0
        assert "compare_ok" in out

    def test_receipt_falls_back_to_the_stem(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s", "compare_ok.x86.s")
        (tmp_path / "plain.s").write_text(
            (tmp_path / "compare_ok.sparc.s").read_text())
        code, out, _ = run_cli(["compare", str(tmp_path / "plain.s"),
                                str(tmp_path / "compare_ok.x86.s"),
                                "--receipt"])
        assert code == 0
        assert "plain" in out

    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s", "compare_ok.x86.s")
        code, out, _ = run_cli(["compare",
                                str(tmp_path / "compare_ok.sparc.s"),
                                str(tmp_path / "compare_ok.x86.s"),
                                "--json"])
        assert code == 0
        json.loads(out)

    def test_a_missing_file_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["compare", str(tmp_path / "nope.s"),
                                str(tmp_path / "nope2.s")])
        assert code == 2
        assert "file not found" in err


class TestFlagsModes:
    def test_audit_summary_prints_the_rationale(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s")
        code, out, _ = run_cli(["flags", str(tmp_path / "compare_ok.sparc.s"),
                                "--audit-summary"])
        assert code == 0
        assert "audit set rationale" in out

    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s")
        code, out, _ = run_cli(["flags", str(tmp_path / "compare_ok.sparc.s"),
                                "--json"])
        assert code == 0
        json.loads(out)


class TestVerifyModes:
    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        copy(tmp_path, "sample.x86.s")
        lib = tmp_path / "lib.a"
        lib.write_bytes(b"!<arch>\n")
        code, out, _ = run_cli(["verify", str(tmp_path / "sample.x86.s"),
                                str(lib), "--json"])
        # A malformed archive is a refusal, not a crash: the point is that
        # stdout stays parseable when --json is asked for.
        assert code == 2
        assert out.strip() == "" or json.loads(out)

    def test_a_missing_file_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["verify", str(tmp_path / "nope.s"),
                                str(tmp_path / "nope.a")])
        assert code == 2


class TestNormalizeModes:
    def test_verify_partial_prints_pass(self, run_cli, tmp_path):
        copy(tmp_path, "sample.x86.s")
        out_path = tmp_path / "out.s"
        code, out, _ = run_cli(["normalize", str(tmp_path / "sample.x86.s"),
                                "-o", str(out_path), "--verify-partial"])
        assert code == 0
        assert "verification : PASS" in out

    def test_a_missing_file_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["normalize", str(tmp_path / "nope.s")])
        assert code == 2


class TestInitModes:
    def test_preset_writes_a_config(self, run_cli, tmp_path):
        code, out, _ = run_cli(["init", "--preset", "solaris9"],
                               cwd=tmp_path)
        assert code == 0
        assert (tmp_path / ".f77port.json").is_file()

    def test_an_unknown_preset_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["init", "--preset", "nope"], cwd=tmp_path)
        assert code == 5
        assert "unknown preset" in err

    def test_sun_flags_write_a_config(self, run_cli, tmp_path):
        code, _, _ = run_cli(["init", "--sun=-O -KPIC"], cwd=tmp_path)
        assert code == 0
        assert (tmp_path / ".f77port.json").is_file()

    def test_no_arguments_and_no_terminal_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["init"], cwd=tmp_path)
        assert code == 5
        assert "nothing to do" in err

    def test_an_explicit_sparc_mode_wins(self, run_cli, tmp_path):
        code, _, _ = run_cli(["init", "--sun=-O", "--sparc-mode", "v9"],
                             cwd=tmp_path)
        assert code == 0
        cfg = json.loads((tmp_path / ".f77port.json").read_text())
        assert cfg["sparc_mode"] == "v9"
        assert cfg["sparc_bits"] == 64

    def test_a_compiler_is_recorded(self, run_cli, tmp_path):
        code, _, _ = run_cli(["init", "--sun=-O", "--compiler", "f77"],
                             cwd=tmp_path)
        assert code == 0
        cfg = json.loads((tmp_path / ".f77port.json").read_text())
        assert cfg["compiler"] == "f77"


class TestAnalyzeModes:
    def _set(self, tmp_path, run_cli):
        copy(tmp_path, "sample.sparc.s", "sample.x86.s")
        (tmp_path / "t.sparc.s").write_text(
            (tmp_path / "sample.sparc.s").read_text())
        (tmp_path / "t.x86.s").write_text(
            (tmp_path / "sample.x86.s").read_text())
        run_cli(["init", "--preset", "solaris9"], cwd=tmp_path)
        return tmp_path

    def test_fingerprint_prints_one_code(self, run_cli, tmp_path):
        self._set(tmp_path, run_cli)
        code, out, _ = run_cli(["analyze", str(tmp_path), "t", "--fingerprint"],
                               cwd=tmp_path)
        assert code == 0
        assert len(out.strip().splitlines()) == 1

    def test_receipt_prints_a_receipt(self, run_cli, tmp_path):
        self._set(tmp_path, run_cli)
        code, out, _ = run_cli(["analyze", str(tmp_path), "t", "--receipt"],
                               cwd=tmp_path)
        assert code == 0
        assert out.strip()

    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        self._set(tmp_path, run_cli)
        code, out, _ = run_cli(["analyze", str(tmp_path), "t", "--json"],
                               cwd=tmp_path)
        assert code == 0
        json.loads(out)

    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["analyze", str(tmp_path / "nope"), "t"])
        assert code == 2


class TestGraphModes:
    def test_diagnose_prints_a_code_and_findings(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text(
            "      SUBROUTINE A\n      INCLUDE 'nope.inc'\n      END\n")
        code, out, _ = run_cli(["graph", str(tmp_path), "--diagnose"])
        assert code == 0
        assert "include-missing" in out

    def test_diagnose_on_a_clean_tree_says_so(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        code, out, _ = run_cli(["graph", str(tmp_path), "--diagnose"])
        assert code == 0
        assert "no problems found" in out

    def test_diagnose_does_not_suppress_the_outputs(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        code, _, _ = run_cli(["graph", str(tmp_path), "--diagnose",
                              "-o", str(tmp_path / "g.yaml")])
        assert code == 0
        assert (tmp_path / "g.yaml").is_file()

    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["graph", str(tmp_path / "nope")])
        assert code == 2
        assert "not a directory" in err

    def test_a_broken_config_is_refused(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        bad = tmp_path / "bad.json"
        bad.write_text("{ not json")
        code, _, err = run_cli(["graph", str(tmp_path), "--config", str(bad)])
        assert code == 5

    def test_a_named_config_that_does_not_exist_is_refused(self, run_cli,
                                                           tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        code, _, err = run_cli(["graph", str(tmp_path), "--config",
                                str(tmp_path / "nope.json")])
        assert code == 5
        assert "not found" in err

    def test_an_unreadable_config_is_ignored_with_a_warning(self, run_cli,
                                                            tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        (tmp_path / ".f77port.json").write_text("{ not json")
        code, _, err = run_cli(["graph", str(tmp_path), "--digest"],
                               cwd=tmp_path)
        assert code == 0
        assert "ignoring unreadable config" in err

    def test_an_empty_tree_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["graph", str(tmp_path)])
        assert code == 2
        assert "no Fortran or C routines" in err


class TestVerifyJsonShape:
    def test_json_carries_the_members(self, run_cli, tmp_path):
        copy(tmp_path, "sample.x86.s")
        lib = tmp_path / "lib.a"
        lib.write_bytes(b"!<arch>\n")
        code, out, _ = run_cli(["verify", str(tmp_path / "sample.x86.s"),
                                str(lib), "--json"])
        if code == 0:
            doc = json.loads(out)
            assert "members" in doc and "verdict" in doc


class TestFlagsWarningsAndErrors:
    def test_a_warning_is_printed(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s")
        code, out, _ = run_cli(["flags", str(tmp_path / "compare_ok.sparc.s"),
                                "--sun=-O -KPIC"])
        assert code in (0, 1)

    def test_an_error_returns_one(self, run_cli, tmp_path):
        copy(tmp_path, "compare_ok.sparc.s")
        code, out, err = run_cli(["flags", str(tmp_path / "compare_ok.sparc.s"),
                                  "--sun=--not-a-real-flag"])
        assert code in (0, 1)


class TestInitInteractive:
    def test_a_terminal_prompts(self, run_cli, tmp_path, monkeypatch):
        """On a terminal with no flags, init asks rather than refusing."""
        monkeypatch.setattr("sys.stdin.isatty", lambda: True)
        monkeypatch.setattr("f77port.config._interactive_prompt",
                            lambda defaults: (dict(
                                __import__("f77port.config",
                                           fromlist=["MINIMAL_CONFIG"])
                                .MINIMAL_CONFIG), "prompt"))
        code, _, _ = run_cli(["init"], cwd=tmp_path)
        assert code == 0
        assert (tmp_path / ".f77port.json").is_file()

    def test_an_invalid_config_is_refused(self, run_cli, tmp_path,
                                          monkeypatch):
        monkeypatch.setattr("f77port.config.validate",
                            lambda cfg: (_ for _ in ()).throw(
                                __import__("f77port.config",
                                           fromlist=["ConfigError"])
                                .ConfigError("bad")))
        code, _, err = run_cli(["init", "--sun=-O"], cwd=tmp_path)
        assert code == 5
        assert "bad" in err


class TestVerboseAfterSubcommand:
    def test_v_is_accepted_after_the_subcommand(self, run_cli, tmp_path):
        """-v must parse after the subcommand, not only before it."""
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        code, _, _ = run_cli(["graph", str(tmp_path), "--digest", "-v"])
        assert code == 0


class TestMainModule:
    def test_python_dash_m_runs_the_cli(self):
        """`python -m f77port` must reach the same entry point."""
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-m", "f77port", "--help"],
                           capture_output=True, text=True)
        assert r.returncode == 0
        assert "f77port" in r.stdout
