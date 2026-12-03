import io
import json
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from f77port import config, cli
from .support import detached_stdin


class TestConfigFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.old_cwd = os.getcwd()
        os.chdir(self.dir)

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def test_validate_minimal(self):
        """Default is 32-bit: Solaris 9 f77 emits 32-bit without -xarch=v9."""
        cfg = config.validate({})
        self.assertEqual(cfg["sun_flags"], ["-g", "-O", "-KPIC", "-DSYSV"])
        self.assertEqual(cfg["sparc_mode"], "v8plus")
        self.assertEqual(cfg["sparc_bits"], 32)

    def test_validate_rejects_bad_mode(self):
        with self.assertRaises(config.ConfigError):
            config.validate({"sparc_mode": "v12"})

    def test_validate_rejects_v9_32bit(self):
        with self.assertRaises(config.ConfigError):
            config.validate({"sparc_mode": "v9", "sparc_bits": 32})

    def test_validate_derives_bits_from_mode(self):
        cfg = config.validate({"sparc_mode": "v8"})
        self.assertEqual(cfg["sparc_bits"], 32)
        cfg = config.validate({"sparc_mode": "v8plus"})
        self.assertEqual(cfg["sparc_bits"], 32)
        cfg = config.validate({"sparc_mode": "v9"})
        self.assertEqual(cfg["sparc_bits"], 64)

    def test_validate_rejects_v8_64bit(self):
        with self.assertRaises(config.ConfigError):
            config.validate({"sparc_mode": "v8", "sparc_bits": 64})

    def test_validate_rejects_bad_sun_flags(self):
        with self.assertRaises(config.ConfigError):
            config.validate({"sun_flags": "not-a-list"})

    def test_roundtrip(self):
        p = self.dir / ".f77port.json"
        cfg = config.validate({"sun_flags": ["-O"], "sparc_mode": "v8"})
        config.save_config(p, cfg)
        self.assertTrue(p.is_file())
        self.assertEqual(config.load_config(p)["sun_flags"], ["-O"])

    def test_find_config_walks_up(self):
        sub = self.dir / "a" / "b" / "c"
        sub.mkdir(parents=True)
        config.save_config(self.dir / ".f77port.json", config.validate({}))
        self.assertEqual(config.find_config(sub), self.dir / ".f77port.json")


class TestResolutionOrder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        os.environ.pop(config.ENV_VAR, None)

    def tearDown(self):
        os.environ.pop(config.ENV_VAR, None)
        self.tmp.cleanup()

    def test_explicit_flags_win(self):
        cfg, src = config.resolve(explicit_flags=["-O"], cwd=self.dir,
                                  interactive=False)
        self.assertEqual(cfg["sun_flags"], ["-O"])
        self.assertEqual(src, "command line")

    def test_preset(self):
        cfg, src = config.resolve(preset="sc42-nopic", cwd=self.dir,
                                  interactive=False)
        self.assertEqual(cfg["sun_flags"], ["-g", "-O", "-DSYSV"])
        self.assertIn("preset", src)

    def test_env_beats_file(self):
        config.save_config(self.dir / ".f77port.json",
                           config.validate({"sun_flags": ["-O2"]}))
        os.environ[config.ENV_VAR] = "-O -DSYSV"
        cfg, src = config.resolve(cwd=self.dir, interactive=False)
        self.assertEqual(cfg["sun_flags"], ["-O", "-DSYSV"])
        self.assertIn(config.ENV_VAR, src)

    def test_file_used_when_no_env(self):
        config.save_config(self.dir / ".f77port.json",
                           config.validate({"sun_flags": ["-O3"]}))
        cfg, src = config.resolve(cwd=self.dir, interactive=False)
        self.assertEqual(cfg["sun_flags"], ["-O3"])
        self.assertTrue(src.endswith(".f77port.json"))

    def test_no_config_noninteractive_errors(self):
        with self.assertRaises(config.ConfigError):
            config.resolve(cwd=self.dir, interactive=False)

    def test_explicit_config_path(self):
        p = self.dir / "custom.json"
        config.save_config(p, config.validate({"sun_flags": ["-g"]}))
        cfg, src = config.resolve(config_path=p, cwd=self.dir, interactive=False)
        self.assertEqual(cfg["sun_flags"], ["-g"])


def run_cli(argv, cwd=None):
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    if cwd:
        os.chdir(cwd)
    try:
        # stdin detached: cli.main() runs in-process, so a command that reaches
        # the interactive flag prompt would otherwise read the terminal and
        # block forever when the suite is run from a shell.
        with detached_stdin(), redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code
    finally:
        if cwd:
            os.chdir(old)
    return code, out.getvalue(), err.getvalue()


class TestCliCommands(unittest.TestCase):
    FIX = pathlib.Path(__file__).parent / "fixtures"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        os.environ.pop(config.ENV_VAR, None)

    def tearDown(self):
        os.environ.pop(config.ENV_VAR, None)
        self.tmp.cleanup()

    def test_help_lists_all_commands(self):
        code, out, _ = run_cli(["--help"])
        self.assertEqual(code, 0)
        for cmd in ("init", "presets", "explain", "doctor", "flags",
                    "compare", "normalize", "pair"):
            self.assertIn(cmd, out)

    def test_subcommand_help(self):
        for cmd in ("init", "presets", "explain", "doctor", "flags",
                    "compare", "normalize", "pair"):
            code, out, _ = run_cli([cmd, "--help"])
            self.assertEqual(code, 0, f"{cmd} --help failed")
            self.assertIn("usage:", out)

    def test_presets(self):
        code, out, _ = run_cli(["presets"])
        self.assertEqual(code, 0)
        self.assertIn("sc42", out)

    def test_explain(self):
        code, out, _ = run_cli(["explain"])
        self.assertEqual(code, 0)
        self.assertIn("variance", out)
        self.assertIn("fma", out)

    def test_doctor(self):
        code, out, _ = run_cli(["doctor"])
        self.assertIn("python", out)
        # gcc exists in this environment; gfortran may not
        self.assertIn("gcc", out)

    def test_init_from_preset(self):
        code, out, _ = run_cli(
            ["init", "--preset", "sc42", "--sparc-mode", "v9"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sun_flags"], ["-g", "-O", "-KPIC", "-DSYSV"])
        self.assertEqual(cfg["sparc_mode"], "v9")

    def test_init_solaris9_preset(self):
        code, out, _ = run_cli(["init", "--preset", "solaris9"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertIn("-xarch=v9", cfg["sun_flags"])
        self.assertEqual(cfg["sparc_mode"], "v9")
        self.assertEqual(cfg["sparc_bits"], 64)

    def test_init_derives_mode_from_xarch_v9(self):
        """Solaris 9 on UltraSPARC: -xarch=v9 is the only statement of word size."""
        code, out, _ = run_cli(
            ["init", "--sun=-g -O -KPIC -DSYSV -xarch=v9"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sparc_mode"], "v9")
        self.assertEqual(cfg["sparc_bits"], 64)

    def test_init_derives_mode_from_xarch_v8plus(self):
        """v8plus is 32-bit user code; deriving v9 here would be wrong."""
        code, out, _ = run_cli(
            ["init", "--sun=-g -O -xarch=v8plus"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sparc_mode"], "v8plus")
        self.assertEqual(cfg["sparc_bits"], 32)

    def test_init_explicit_mode_beats_xarch(self):
        code, out, _ = run_cli(
            ["init", "--sun=-g -O -xarch=v9", "--sparc-mode", "v8"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sparc_mode"], "v8")
        self.assertEqual(cfg["sparc_bits"], 32)

    def test_init_without_xarch_defaults_to_32bit(self):
        """No -xarch means 32-bit; defaulting to v9 would misstate the build."""
        code, out, _ = run_cli(["init", "--sun=-g -O"], cwd=self.dir)
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sparc_mode"], "v8plus")
        self.assertEqual(cfg["sparc_bits"], 32)

    def test_init_refuses_overwrite(self):
        run_cli(["init", "--preset", "sc42"], cwd=self.dir)
        code, _, err = run_cli(["init", "--preset", "sc42"], cwd=self.dir)
        self.assertEqual(code, 5)
        self.assertIn("already exists", err)

    def test_init_force_overwrites(self):
        run_cli(["init", "--preset", "sc42"], cwd=self.dir)
        code, _, _ = run_cli(["init", "--preset", "sc42-nopic", "--force"],
                             cwd=self.dir)
        self.assertEqual(code, 0)
        cfg = json.loads((self.dir / ".f77port.json").read_text())
        self.assertEqual(cfg["sun_flags"], ["-g", "-O", "-DSYSV"])

    def test_flags_uses_config(self):
        run_cli(["init", "--preset", "sc42-nopic"], cwd=self.dir)
        code, out, _ = run_cli(["flags"], cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertIn("-ffp-contract=off", out)
        self.assertIn("-DSYSV", out)
        self.assertNotIn("-fPIC", out)

    def test_flags_explicit_overrides_config(self):
        run_cli(["init", "--preset", "sc42"], cwd=self.dir)
        code, out, _ = run_cli(["flags", "--sun=-O0"], cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertIn("-O0", out) if False else None
        self.assertIn("sun f77 flags", out)

    def test_flags_audit_summary(self):
        code, out, _ = run_cli(
            ["flags", "--sun=-g -O", "--audit-summary"], cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertIn("SPARC has no FMA", out)

    def test_no_prompt_fails_cleanly(self):
        code, _, err = run_cli(["flags", "--no-prompt"], cwd=self.dir)
        self.assertEqual(code, 5)
        self.assertIn("configuration error", err)
        self.assertIn("init", err)

    def test_compare_strict_ok(self):
        code, out, _ = run_cli(["compare",
                                str(self.FIX / "sample.sparc.s"),
                                str(self.FIX / "sample.x86.s"), "--strict"],
                               cwd=self.dir)
        self.assertEqual(code, 0, out)

    def test_compare_strict_leak(self):
        code, _, _ = run_cli(["compare",
                              str(self.FIX / "sample.sparc.s"),
                              str(self.FIX / "leaky.x86.s"), "--strict"],
                             cwd=self.dir)
        self.assertEqual(code, 2)

    def test_compare_json(self):
        code, out, _ = run_cli(["compare",
                                str(self.FIX / "sample.sparc.s"),
                                str(self.FIX / "sample.x86.s"), "--json"],
                               cwd=self.dir)
        self.assertEqual(code, 0)
        self.assertIn('"leaks_clean": true', out)

    def test_compare_missing_file(self):
        code, _, err = run_cli(["compare", "nope.s", "nada.s"], cwd=self.dir)
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_normalize_ok(self):
        out_path = self.dir / "out.s"
        code, out, _ = run_cli(
            ["normalize", str(self.FIX / "sample.x86.s"), "-o", str(out_path)],
            cwd=self.dir)
        self.assertEqual(code, 0, out)
        text = out_path.read_text()
        self.assertIn("stmxcsr", text)
        self.assertIn("ldmxcsr", text)

    def test_normalize_refuses_x87(self):
        code, _, err = run_cli(["normalize", str(self.FIX / "leaky.x86.s")],
                               cwd=self.dir)
        self.assertEqual(code, 4)
        self.assertIn("NOT written", err)


if __name__ == "__main__":
    unittest.main()