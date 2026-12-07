"""The ``graph`` config section: defaults, overrides, and rejection.

These settings are policy, not domain facts, so they are overridable. The tests
here pin two things: a partial section merges over the defaults (a user who
only wants a different CDN should not restate every weight), and a typo is
rejected rather than silently ignored -- a misspelled weight name would
otherwise leave the ranking wrong with no diagnostic.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from f77port import config, trace


class TestDefaults:
    def test_a_config_with_no_graph_section_gets_the_defaults(self):
        cfg = config.validate({"sun_flags": ["-g"]})
        assert cfg["graph"] == config.GRAPH_DEFAULTS

    def test_the_defaults_are_not_shared_between_configs(self):
        """Mutating one config's weights must not affect the next."""
        a = config.validate({"sun_flags": ["-g"]})
        a["graph"]["weights"]["name"] = 999.0
        b = config.validate({"sun_flags": ["-g"]})
        assert b["graph"]["weights"]["name"] == config.GRAPH_DEFAULTS["weights"]["name"]

    def test_default_max_files(self):
        cfg = config.validate({"sun_flags": ["-g"]})
        assert cfg["graph"]["max_files"] == 20000

    def test_default_plotly_cdn_is_pinned(self):
        """An unpinned URL means the page can change under a reader."""
        cfg = config.validate({"sun_flags": ["-g"]})
        assert "plotly-2.27.0" in cfg["graph"]["plotly_cdn"]


class TestOverrides:
    def test_a_partial_section_merges_over_the_defaults(self):
        cfg = config.validate({
            "sun_flags": ["-g"],
            "graph": {"max_files": 50},
        })
        assert cfg["graph"]["max_files"] == 50
        assert cfg["graph"]["plotly_cdn"] == config.GRAPH_DEFAULTS["plotly_cdn"]
        assert cfg["graph"]["weights"] == config.GRAPH_DEFAULTS["weights"]

    def test_a_single_weight_can_be_overridden(self):
        cfg = config.validate({
            "sun_flags": ["-g"],
            "graph": {"weights": {"reads_input": 0.0}},
        })
        assert cfg["graph"]["weights"]["reads_input"] == 0.0
        assert cfg["graph"]["weights"]["name"] == 10.0

    def test_plotly_cdn_can_be_overridden(self):
        cfg = config.validate({
            "sun_flags": ["-g"],
            "graph": {"plotly_cdn": "https://mirror/plotly.js"},
        })
        assert cfg["graph"]["plotly_cdn"] == "https://mirror/plotly.js"

    def test_an_integer_weight_becomes_a_float(self):
        cfg = config.validate({
            "sun_flags": ["-g"],
            "graph": {"weights": {"name": 20}},
        })
        assert cfg["graph"]["weights"]["name"] == 20.0
        assert isinstance(cfg["graph"]["weights"]["name"], float)


class TestRejection:
    def test_an_unknown_graph_key_is_rejected(self):
        with pytest.raises(config.ConfigError, match="unknown key"):
            config.validate({"sun_flags": ["-g"], "graph": {"max_file": 5}})

    def test_an_unknown_weight_is_rejected(self):
        """A typo must not silently do nothing."""
        with pytest.raises(config.ConfigError, match="unknown key"):
            config.validate({
                "sun_flags": ["-g"],
                "graph": {"weights": {"nmae": 5.0}},
            })

    def test_a_non_object_graph_is_rejected(self):
        with pytest.raises(config.ConfigError, match="must be an object"):
            config.validate({"sun_flags": ["-g"], "graph": [1, 2]})

    def test_a_non_object_weights_is_rejected(self):
        with pytest.raises(config.ConfigError, match="must be an object"):
            config.validate({"sun_flags": ["-g"], "graph": {"weights": 5}})

    @pytest.mark.parametrize("value", [0, -1, "many", 1.5, True])
    def test_a_bad_max_files_is_rejected(self, value):
        with pytest.raises(config.ConfigError, match="positive integer"):
            config.validate({"sun_flags": ["-g"],
                             "graph": {"max_files": value}})

    @pytest.mark.parametrize("value", ["", "   ", 5, None])
    def test_a_bad_plotly_cdn_is_rejected(self, value):
        with pytest.raises(config.ConfigError, match="non-empty string"):
            config.validate({"sun_flags": ["-g"],
                             "graph": {"plotly_cdn": value}})

    @pytest.mark.parametrize("value", ["big", None, True])
    def test_a_non_numeric_weight_is_rejected(self, value):
        with pytest.raises(config.ConfigError, match="must be a number"):
            config.validate({"sun_flags": ["-g"],
                             "graph": {"weights": {"name": value}}})

    def test_a_negative_weight_is_rejected(self):
        with pytest.raises(config.ConfigError, match="not be negative"):
            config.validate({"sun_flags": ["-g"],
                             "graph": {"weights": {"name": -1.0}}})

    def test_a_path_decay_above_one_is_rejected(self):
        """A decay of 1.0 or more means distance never reduces the score."""
        with pytest.raises(config.ConfigError, match="at most 1.0"):
            config.validate({"sun_flags": ["-g"],
                             "graph": {"weights": {"path_decay": 1.5}}})

    def test_a_path_decay_of_exactly_one_is_allowed(self):
        cfg = config.validate({"sun_flags": ["-g"],
                               "graph": {"weights": {"path_decay": 1.0}}})
        assert cfg["graph"]["weights"]["path_decay"] == 1.0


class TestWeightsObject:
    def test_defaults_match_the_module_constants(self):
        w = trace.Weights()
        assert w.name == trace.W_NAME
        assert w.path_decay == trace.PATH_DECAY

    def test_overrides_are_applied(self):
        w = trace.Weights({"name": 99.0, "reads_input": 0.0})
        assert w.name == 99.0
        assert w.reads_input == 0.0
        assert w.number == trace.W_NUMBER

    def test_an_unknown_key_is_ignored(self):
        """The config validator rejects typos; the object stays tolerant."""
        w = trace.Weights({"nonsense": 5.0})
        assert w.name == trace.W_NAME

    def test_as_dict_round_trips(self):
        w = trace.Weights({"name": 42.0})
        assert w.as_dict()["name"] == 42.0
        assert set(w.as_dict()) == set(config.GRAPH_DEFAULTS["weights"])

    def test_two_weights_objects_are_independent(self):
        a = trace.Weights({"name": 1.0})
        b = trace.Weights()
        assert a.name == 1.0
        assert b.name == trace.W_NAME


class TestWeightsAffectRanking:
    def test_a_zero_weight_removes_that_evidence(self, tmp_path):
        """Setting reads_input to 0 must stop it scoring."""
        (tmp_path / "a.f").write_text(
            "      PROGRAM M\n      READ(5,*) N\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("100 1.0e-8\n")

        from f77port import callgraph
        g = callgraph.build([tmp_path], follow_makefile=False)

        default = trace.trace(g, inp)
        zeroed = trace.trace(g, inp, weights=trace.Weights({"reads_input": 0.0}))
        assert default.candidates[0].score > zeroed.candidates[0].score

    def test_a_larger_name_weight_increases_the_score(self, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE SPLINE\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("SPLINE\n")

        from f77port import callgraph
        g = callgraph.build([tmp_path], follow_makefile=False)

        default = trace.trace(g, inp)
        boosted = trace.trace(g, inp, weights=trace.Weights({"name": 100.0}))
        assert boosted.candidates[0].score > default.candidates[0].score


class TestConfigFileIsRead:
    def test_graph_reads_the_config_file(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        (tmp_path / ".f77port.json").write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"plotly_cdn": "https://mirror/plotly.js"},
        }))
        html = tmp_path / "g.html"
        code, _, _ = run_cli(["graph", ".", "-o", str(tmp_path / "cg.yaml"),
                              "--html", str(html)])
        assert code == 0
        assert "mirror/plotly.js" in html.read_text()

    def test_an_explicit_config_path_is_used(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        cfg = tmp_path / "custom.json"
        cfg.write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"plotly_cdn": "https://custom/plotly.js"},
        }))
        html = tmp_path / "g.html"
        code, _, _ = run_cli(["graph", str(tmp_path), "-o",
                              str(tmp_path / "cg.yaml"),
                              "--html", str(html),
                              "--config", str(cfg)])
        assert code == 0
        assert "custom/plotly.js" in html.read_text()

    def test_a_missing_explicit_config_exits_5(self, run_cli, tmp_path):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        code, _, err = run_cli(["graph", str(tmp_path), "-o",
                                str(tmp_path / "cg.yaml"),
                                "--config", str(tmp_path / "nope.json")])
        assert code == 5
        assert "configuration error" in err

    def test_a_broken_config_is_ignored_with_a_warning(self, run_cli, tmp_path,
                                                       monkeypatch):
        """A read-only scan must still work when the config is broken."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        (tmp_path / ".f77port.json").write_text("{ broken")
        code, _, err = run_cli(["graph", ".", "-o", str(tmp_path / "cg.yaml")])
        assert code == 0
        assert "ignoring unreadable config" in err

    def test_trace_reads_the_weights(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.f").write_text("      SUBROUTINE SPLINE\n      END\n")
        inp = tmp_path / "in.dat"
        inp.write_text("SPLINE\n")
        (tmp_path / ".f77port.json").write_text(json.dumps({
            "sun_flags": ["-g"],
            "graph": {"weights": {"name": 100.0}},
        }))
        code, out, _ = run_cli(["trace", ".", str(inp), "--json"])
        assert code == 0
        doc = json.loads(out)
        assert doc["candidates"][0]["score"] >= 100.0
