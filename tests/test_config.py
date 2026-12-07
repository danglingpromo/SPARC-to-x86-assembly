"""Config validation and the CLI commands not covered elsewhere.

Resolution precedence lives in test_config_precedence.py, the general
subcommands in test_cli_commands.py, and compare/normalize exit codes in
test_cli.py. What is left here is validation rules and the parts of init/flags
that read a config file back.
"""

from __future__ import annotations

import json

import pytest

from f77port import config


class TestValidate:
    def test_defaults_to_32_bit(self):
        """Solaris 9 f77 emits 32-bit SPARC when no -xarch is given."""
        cfg = config.validate({})
        assert cfg["sun_flags"] == ["-g", "-O", "-KPIC", "-DSYSV"]
        assert cfg["sparc_mode"] == "v8plus"
        assert cfg["sparc_bits"] == 32

    @pytest.mark.parametrize("bad", ["v12", "", None, 9])
    def test_rejects_unknown_mode(self, bad):
        with pytest.raises(config.ConfigError, match="sparc_mode"):
            config.validate({"sparc_mode": bad})

    @pytest.mark.parametrize("mode,bits", [("v8", 64), ("v8plus", 64),
                                           ("v9", 32)])
    def test_rejects_contradictory_word_size(self, mode, bits):
        with pytest.raises(config.ConfigError, match="implies"):
            config.validate({"sparc_mode": mode, "sparc_bits": bits})

    @pytest.mark.parametrize("mode,bits", [("v8", 32), ("v8plus", 32),
                                           ("v9", 64)])
    def test_bits_derived_from_mode(self, mode, bits):
        assert config.validate({"sparc_mode": mode})["sparc_bits"] == bits

    def test_stating_the_implied_word_size_is_accepted(self):
        """Redundant is not contradictory."""
        cfg = config.validate({"sparc_mode": "v9", "sparc_bits": 64})
        assert cfg["sparc_bits"] == 64

    @pytest.mark.parametrize("bad", ["not-a-list", ["-g", 3], 7])
    def test_rejects_non_string_flag_lists(self, bad):
        with pytest.raises(config.ConfigError, match="sun_flags"):
            config.validate({"sun_flags": bad})


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(config.ENV_VAR, raising=False)
    return tmp_path


def written(cwd):
    return json.loads((cwd / config.CONFIG_NAME).read_text())


class TestHelp:
    COMMANDS = ("init", "presets", "explain", "doctor", "flags", "compare",
                "normalize", "pair", "analyze", "decode", "build-lib",
                "graph", "trace")

    def test_top_level_help_lists_every_command(self, run_cli):
        code, out, _ = run_cli(["--help"])
        assert code == 0
        for cmd in self.COMMANDS:
            assert cmd in out

    def test_every_subcommand_has_usage(self, run_cli):
        for cmd in self.COMMANDS:
            code, out, _ = run_cli([cmd, "--help"])
            assert code == 0, f"{cmd} --help failed"
            assert "usage:" in out


class TestInit:
    def test_preset_flags_are_written_verbatim(self, run_cli, cwd):
        code, out, _ = run_cli(["init", "--preset", "sc42"])
        assert code == 0, out
        cfg = written(cwd)
        assert cfg["sun_flags"] == ["-g", "-O", "-KPIC", "-DSYSV"]

    def test_solaris9_preset_is_64_bit(self, run_cli, cwd):
        code, out, _ = run_cli(["init", "--preset", "solaris9"])
        assert code == 0, out
        cfg = written(cwd)
        assert "-xarch=v9" in cfg["sun_flags"]
        assert (cfg["sparc_mode"], cfg["sparc_bits"]) == ("v9", 64)

    @pytest.mark.parametrize("sun,mode,bits", [
        ("-g -O -KPIC -DSYSV -xarch=v9", "v9", 64),
        ("-g -O -xarch=v8plus", "v8plus", 32),
        # No -xarch means 32-bit; defaulting to v9 would misstate the build.
        ("-g -O", "v8plus", 32),
    ])
    def test_word_size_derived_from_xarch(self, run_cli, cwd, sun, mode, bits):
        code, out, _ = run_cli(["init", f"--sun={sun}"])
        assert code == 0, out
        cfg = written(cwd)
        assert (cfg["sparc_mode"], cfg["sparc_bits"]) == (mode, bits)


class TestFlags:
    def test_reads_the_config_file(self, run_cli, cwd):
        run_cli(["init", "--preset", "sc42-nopic"])
        code, out, _ = run_cli(["flags"])
        assert code == 0
        assert "-ffp-contract=off" in out
        assert "-DSYSV" in out
        assert "-fPIC" not in out

    def test_explicit_flags_beat_the_config_file(self, run_cli, cwd):
        run_cli(["init", "--preset", "sc42"])
        code, out, _ = run_cli(["flags", "--sun=-O0"])
        assert code == 0
        assert "-fPIC" not in out

    def test_audit_summary_explains_the_choices(self, run_cli, cwd):
        code, out, _ = run_cli(["flags", "--sun=-g -O", "--audit-summary"])
        assert code == 0
        assert "SPARC has no FMA" in out

    def test_no_prompt_fails_cleanly(self, run_cli, cwd):
        code, _, err = run_cli(["flags", "--no-prompt"])
        assert code == 5
        assert "configuration error" in err
        assert "init" in err


class TestCompareAndNormalize:
    def test_compare_json_report(self, run_cli, fixtures_dir, cwd):
        code, out, _ = run_cli(["compare",
                                str(fixtures_dir / "sample.sparc.s"),
                                str(fixtures_dir / "sample.x86.s"), "--json"])
        assert code == 0
        # --json appends the machine-readable block after the human report.
        doc = json.loads(out[out.index("{"):])
        assert doc["leaks_clean"] is True
        assert doc["ratio_ok"] is True

    def test_compare_missing_files(self, run_cli, cwd):
        code, _, err = run_cli(["compare", "nope.s", "nada.s"])
        assert code == 2
        assert "not found" in err

    def test_normalize_writes_guarded_assembly(self, run_cli, fixtures_dir,
                                               cwd):
        out_path = cwd / "out.s"
        code, out, _ = run_cli(["normalize",
                                str(fixtures_dir / "sample.x86.s"),
                                "-o", str(out_path)])
        assert code == 0, out
        text = out_path.read_text()
        assert "stmxcsr" in text and "ldmxcsr" in text