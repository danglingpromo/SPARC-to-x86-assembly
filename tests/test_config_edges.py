"""Config validation branches and the trace command's config handling.

The trace command duplicates the graph command's config lookup on purpose --
the two commands must not import each other -- so its branches are tested
separately rather than assumed to be covered by the graph tests.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from f77port import config


class TestValidateEdges:
    def test_a_non_object_top_level_is_rejected(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text("[1, 2, 3]")
        with pytest.raises(config.ConfigError, match="top level must be an object"):
            config.load_config(p)

    def test_a_non_string_compiler_is_rejected(self):
        with pytest.raises(config.ConfigError, match="compiler must be a string"):
            config.validate({"sun_flags": ["-g"], "compiler": 5})

    def test_a_non_list_extra_flags_is_rejected(self):
        with pytest.raises(config.ConfigError,
                           match="extra_compiler_flags must be a list"):
            config.validate({"sun_flags": ["-g"],
                             "extra_compiler_flags": "oops"})

    def test_extra_flags_are_coerced_to_strings(self):
        cfg = config.validate({"sun_flags": ["-g"],
                               "extra_compiler_flags": [1, 2]})
        assert cfg["extra_compiler_flags"] == ["1", "2"]

    def test_an_unreadable_config_file_raises(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text("{ not json")
        with pytest.raises(config.ConfigError, match="cannot read"):
            config.load_config(p)


class TestTraceConfig:
    def test_a_missing_explicit_config_exits_5(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        code, _, err = run_cli(["trace", str(tmp_path), str(inp),
                                "--config", str(tmp_path / "nope.json")])
        assert code == 5
        assert "configuration error" in err

    def test_an_explicit_config_is_used(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE SPLINE\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("SPLINE\n")
        cfg = tmp_path / "custom.json"
        cfg.write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"weights": {"name": 100.0}},
        }))
        code, out, _ = run_cli(["trace", str(tmp_path), str(inp),
                                "--config", str(cfg), "--json"])
        assert code == 0
        assert json.loads(out)["candidates"][0]["score"] >= 100.0

    def test_a_broken_config_is_ignored_with_a_warning(self, run_cli, tmp_path,
                                                       monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        (tmp_path / ".f77port.json").write_text("{ broken")
        code, _, err = run_cli(["trace", ".", str(inp)])
        assert code == 0
        assert "ignoring unreadable config" in err

    def test_max_files_from_the_config_limits_the_scan(self, run_cli, tmp_path,
                                                       monkeypatch):
        monkeypatch.chdir(tmp_path)
        for i in range(5):
            (tmp_path / f"f{i}.f").write_text(
                f"      SUBROUTINE S{i}\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("S0\n")
        (tmp_path / ".f77port.json").write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"max_files": 2},
        }))
        code, out, _ = run_cli(["trace", ".", str(inp), "--json"])
        assert code == 0
        # Only two files were scanned, so at most two routines exist.
        assert len(json.loads(out)["candidates"]) <= 2


class TestGraphConfigEdges:
    def test_max_files_from_the_config_limits_the_scan(self, run_cli, tmp_path,
                                                       monkeypatch):
        monkeypatch.chdir(tmp_path)
        for i in range(5):
            (tmp_path / f"f{i}.f").write_text(
                f"      SUBROUTINE S{i}\n      END\n")
        (tmp_path / ".f77port.json").write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"max_files": 2},
        }))
        code, out, _ = run_cli(["graph", ".", "--json"])
        assert code == 0
        assert json.loads(out)["meta"]["stats"]["files"] <= 2

    def test_an_explicit_limit_wins_over_the_config(self, run_cli, tmp_path,
                                                    monkeypatch):
        monkeypatch.chdir(tmp_path)
        for i in range(5):
            (tmp_path / f"f{i}.f").write_text(
                f"      SUBROUTINE S{i}\n      END\n")
        (tmp_path / ".f77port.json").write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"max_files": 2},
        }))
        code, out, _ = run_cli(["graph", ".", "--json", "--limit", "4"])
        assert code == 0
        assert json.loads(out)["meta"]["stats"]["files"] == 4
