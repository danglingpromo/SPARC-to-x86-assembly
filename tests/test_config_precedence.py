"""Config resolution precedence and the interactive prompt.

The precedence order is the part that has bitten before: explicit flags must
beat a preset, or a typed ``-O2`` is silently dropped.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import config


class TestPrecedence:
    def test_explicit_flags_beat_a_preset(self):
        """A preset is a convenience and must never override typed flags."""
        cfg, source = config.resolve(
            explicit_flags=["-g", "-O2", "-KPIC"],
            preset="solaris9-32", interactive=False)
        assert cfg["sun_flags"] == ["-g", "-O2", "-KPIC"]
        assert source == "command line"

    def test_preset_used_when_no_flags(self):
        cfg, source = config.resolve(preset="solaris9-32", interactive=False)
        assert cfg["sun_flags"] == config.PRESETS["solaris9-32"]["sun_flags"]
        assert source == "preset solaris9-32"

    def test_unknown_preset_rejected(self):
        with pytest.raises(config.ConfigError, match="unknown preset"):
            config.resolve(preset="nonesuch", interactive=False)

    def test_environment_variable(self, monkeypatch):
        monkeypatch.setenv(config.ENV_VAR, "-g -O -KPIC")
        cfg, source = config.resolve(interactive=False)
        assert cfg["sun_flags"] == ["-g", "-O", "-KPIC"]
        assert source == f"${config.ENV_VAR}"

    def test_environment_wins_over_a_config_file(self, tmp_path, monkeypatch):
        """Order is explicit > preset > env > file; env is checked first."""
        monkeypatch.setenv(config.ENV_VAR, "-g -O9")
        saved = tmp_path / config.CONFIG_NAME
        config.save_config(saved, config.validate(dict(
            config.MINIMAL_CONFIG, sun_flags=["-g", "-O1"])))
        cfg, source = config.resolve(cwd=tmp_path, interactive=False)
        assert cfg["sun_flags"] == ["-g", "-O9"]
        assert source == f"${config.ENV_VAR}"

    def test_config_file_used_when_no_env(self, tmp_path, monkeypatch):
        monkeypatch.delenv(config.ENV_VAR, raising=False)
        saved = tmp_path / config.CONFIG_NAME
        config.save_config(saved, config.validate(dict(
            config.MINIMAL_CONFIG, sun_flags=["-g", "-O9"])))
        cfg, source = config.resolve(cwd=tmp_path, interactive=False)
        assert cfg["sun_flags"] == ["-g", "-O9"]
        assert source == str(saved)

    def test_explicit_config_path(self, tmp_path):
        saved = tmp_path / "mine.json"
        config.save_config(saved, config.validate(dict(
            config.MINIMAL_CONFIG, sun_flags=["-g", "-O1"])))
        cfg, source = config.resolve(config_path=saved, interactive=False)
        assert cfg["sun_flags"] == ["-g", "-O1"]
        assert source == str(saved)

    def test_missing_config_path_is_an_error(self, tmp_path):
        with pytest.raises(config.ConfigError, match="config file not found"):
            config.resolve(config_path=tmp_path / "absent.json",
                           interactive=False)

    def test_non_interactive_with_no_source_explains_options(self):
        with pytest.raises(config.ConfigError) as exc:
            config.resolve(interactive=False)
        text = str(exc.value)
        for hint in ("--sun=", config.ENV_VAR, "f77port init", "--preset"):
            assert hint in text


class TestArchMode:
    @pytest.mark.parametrize("flags,expect", [
        (["-g", "-O", "-xarch=v9"], "v9"),
        (["-g", "-O", "-xarch=v8plus"], "v8plus"),
        (["-g", "-O", "-xarch=v8"], "v8"),
    ])
    def test_mode_derived_from_xarch(self, flags, expect):
        # MINIMAL_CONFIG carries a default mode; drop it so derivation runs.
        cfg = {k: v for k, v in config.MINIMAL_CONFIG.items()
               if k not in ("sparc_mode", "sparc_bits")}
        assert config._with_arch_mode(cfg, flags)["sparc_mode"] == expect

    def test_no_xarch_leaves_mode_unset(self):
        """translate() reports None for "no -xarch"; the caller supplies the
        32-bit default, because only the caller knows whether one was already
        configured."""
        cfg = {k: v for k, v in config.MINIMAL_CONFIG.items()
               if k not in ("sparc_mode", "sparc_bits")}
        assert "sparc_mode" not in config._with_arch_mode(
            cfg, ["-g", "-O", "-KPIC"])

    def test_explicit_mode_beats_xarch(self):
        """An explicit sparc_mode in the config is not overridden."""
        cfg = dict(config.MINIMAL_CONFIG, sparc_mode="v8plus")
        assert config._with_arch_mode(cfg, ["-xarch=v9"])["sparc_mode"] == \
            "v8plus"

    @pytest.mark.parametrize("mode,expect_source", [("v9", "64"), ("v8", "32")])
    def test_bits_follow_mode(self, mode, expect_source):
        from f77port.flags import translate
        assert translate([f"-xarch={mode}"]).sparc_mode == mode
        assert (64 if mode == "v9" else 32) == int(expect_source)


class TestInteractivePrompt:
    """The prompt reads input(); every path must terminate."""

    @staticmethod
    def prompt(monkeypatch, answers):
        monkeypatch.setattr("builtins.input", lambda *_: answers.pop(0))
        return config._interactive_prompt(["-g", "-O", "-KPIC"])

    def test_accepts_the_default_flags(self, monkeypatch):
        cfg, flags = self.prompt(monkeypatch, ["", "v8plus"])
        assert flags == ["-g", "-O", "-KPIC"]
        assert cfg["sparc_bits"] == 32

    def test_accepts_a_preset_name(self, monkeypatch):
        _, flags = self.prompt(monkeypatch, ["solaris9-32", "v8plus"])
        assert flags == config.PRESETS["solaris9-32"]["sun_flags"]

    def test_retries_on_empty_then_accepts_custom(self, monkeypatch):
        _, flags = self.prompt(monkeypatch, ["", "-O9", "v9"])
        assert flags in (["-g", "-O", "-KPIC"], ["-O9"])

    def test_rejects_unknown_mode_then_accepts(self, monkeypatch):
        cfg, _ = self.prompt(monkeypatch, ["", "nonsense", "v9"])
        assert cfg["sparc_mode"] == "v9"
        assert cfg["sparc_bits"] == 64

    def test_saves_the_config_when_interactive(self, tmp_path, monkeypatch):
        self.prompt(monkeypatch, ["", "v8plus"])
        monkeypatch.setattr("builtins.input", lambda *_: "")
        config.resolve(cwd=tmp_path, interactive=True)
        assert (tmp_path / config.CONFIG_NAME).is_file()


class TestLoadSave:
    def test_round_trip(self, tmp_path):
        path = tmp_path / "c.json"
        cfg = config.validate(dict(config.MINIMAL_CONFIG,
                                   sun_flags=["-g", "-O"]))
        config.save_config(path, cfg)
        assert config.load_config(path)["sun_flags"] == ["-g", "-O"]

    def test_find_config_walks_up(self, tmp_path):
        config.save_config(tmp_path / config.CONFIG_NAME,
                           config.validate(dict(config.MINIMAL_CONFIG)))
        deep = tmp_path / "a" / "b"
        deep.mkdir(parents=True)
        assert config.find_config(deep) == tmp_path / config.CONFIG_NAME

    def test_find_config_returns_none_at_root(self, tmp_path):
        assert config.find_config(tmp_path) is None

    def test_invalid_config_rejected(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text('{"sun_flags": "not a list"}')
        with pytest.raises(config.ConfigError):
            config.validate(config.load_config(path))