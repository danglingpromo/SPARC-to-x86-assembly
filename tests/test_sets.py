"""Tests for the set-based workflow (f77port analyze DIR NAME)."""

import os
import pathlib
import tempfile
import unittest

from f77port import sets

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SPARC_FIXTURE = FIXTURES / "sample.sparc.s"
X86_FIXTURE = FIXTURES / "sample.x86.s"

SAX_F = """\
      SUBROUTINE SAXPY(N, S, X, A)
      INTEGER N, I
      DOUBLE PRECISION S, X(*), A(*)
      DO 10 I = 1, N
        A(I) = A(I) + X(I)*S
   10 CONTINUE
      RETURN
      END
"""


class TestDiscover(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _touch(self, *names):
        for n in names:
            (self.dir / n).write_text("! x\n")

    def test_finds_all_six(self):
        self._touch("t.sparc.f", "t.sparc.F", "t.sparc.s",
                    "t.x86.f", "t.x86.F", "t.x86.s")
        f = sets.discover(self.dir, "t")
        self.assertEqual(len(f.found), 6)
        self.assertEqual(f.sparc_asm.name, "t.sparc.s")

    def test_partial_set(self):
        self._touch("t.sparc.s", "t.x86.f")
        f = sets.discover(self.dir, "t")
        self.assertEqual(sorted(f.found), ["sparc.s", "x86.f"])
        self.assertIsNone(f.x86_asm)
        self.assertEqual(f.x86_source.name, "t.x86.f")

    def test_prefers_lowercase_source(self):
        self._touch("t.sparc.s", "t.x86.f", "t.x86.F")
        f = sets.discover(self.dir, "t")
        self.assertEqual(f.x86_source.name, "t.x86.f")

    def test_output_naming(self):
        self._touch("t.sparc.s")
        f = sets.discover(self.dir, "t")
        self.assertEqual(f.out("s").name, "t.new.x86.s")
        self.assertEqual(f.out("o").name, "t.new.x86.o")

    def test_missing_set_lists_patterns(self):
        with self.assertRaises(sets.SetError) as cm:
            sets.discover(self.dir, "ghost")
        msg = str(cm.exception)
        self.assertIn("ghost.sparc.s", msg)
        self.assertIn("ghost.x86.f", msg)

    def test_bad_directory(self):
        with self.assertRaises(sets.SetError) as cm:
            sets.discover(self.dir / "nope", "t")
        self.assertIn("not a directory", str(cm.exception))


class TestAnalyze(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _make_set(self, with_x86_asm=True, with_source=True):
        (self.dir / "myTest.sparc.s").write_text(SPARC_FIXTURE.read_text())
        if with_x86_asm:
            (self.dir / "myTest.x86.s").write_text(X86_FIXTURE.read_text())
        if with_source:
            (self.dir / "myTest.x86.f").write_text(SAX_F)

    def test_full_set_passes_and_writes_new_files(self):
        self._make_set()
        res = sets.analyze(self.dir, "myTest")
        self.assertEqual(res.verdict, "PASS", res.problems)
        self.assertTrue(res.new_asm.is_file())
        self.assertEqual(res.new_asm.name, "myTest.new.x86.s")
        text = res.new_asm.read_text()
        self.assertIn("stmxcsr", text)
        self.assertIn("f77port normalized assembly", text)
        self.assertIn("myTest.sparc.s", text)
        # input files untouched
        self.assertEqual((self.dir / "myTest.x86.s").read_text(),
                         X86_FIXTURE.read_text())

    def test_dry_run_writes_nothing(self):
        self._make_set()
        res = sets.analyze(self.dir, "myTest", write=False)
        self.assertEqual(res.verdict, "PASS", res.problems)
        self.assertIsNone(res.new_asm)
        self.assertEqual(list(self.dir.glob("*.new.x86.*")), [])

    def test_missing_sparc_asm_errors_with_recipe(self):
        (self.dir / "myTest.x86.f").write_text(SAX_F)
        with self.assertRaises(sets.SetError) as cm:
            sets.analyze(self.dir, "myTest")
        msg = str(cm.exception)
        self.assertIn("missing myTest.sparc.s", msg)
        self.assertIn("f77 -g -O -KPIC -DSYSV -S", msg)
        self.assertIn("Solaris 9", msg)
        # The recipe must not claim -xarch=v9: the target build has none, and
        # adding it would produce a reference with a different word size.
        self.assertNotIn("-xarch=v9", msg)

    def test_missing_both_x86_forms_errors(self):
        (self.dir / "myTest.sparc.s").write_text(SPARC_FIXTURE.read_text())
        with self.assertRaises(sets.SetError) as cm:
            sets.analyze(self.dir, "myTest")
        self.assertIn("missing both", str(cm.exception))

    def test_failure_verdict_on_leaky_assembly(self):
        (self.dir / "myTest.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.dir / "myTest.x86.s").write_text(
            (FIXTURES / "leaky.x86.s").read_text())
        res = sets.analyze(self.dir, "myTest", write=False)
        self.assertEqual(res.verdict, "FAIL")
        self.assertTrue(any("fma" in p for p in res.problems))
        self.assertTrue(any("x87" in p for p in res.problems))

    def test_instruction_diff_recorded(self):
        self._make_set()
        res = sets.analyze(self.dir, "myTest", write=False)
        # the MXCSR guard adds integer instructions
        self.assertIn("int", res.diffs)
        before, after = res.diffs["int"]
        self.assertGreater(after, before)

    def test_render_mentions_verdict_and_outputs(self):
        self._make_set()
        res = sets.analyze(self.dir, "myTest")
        text = sets.render(res)
        self.assertIn("set 'myTest'", text)
        self.assertIn("VERDICT: PASS", text)
        self.assertIn("myTest.new.x86.s", text)
        # The verdict must state what was checked: operation mix + verify gate.
        # It must not claim the builds were run and compared, which they are not.
        self.assertIn("operation mix matches", text)
        self.assertIn("passed verification", text)
        self.assertIn("transcendental", text)

    def test_render_fail_advises_not_to_splice(self):
        (self.dir / "myTest.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.dir / "myTest.x86.s").write_text(
            (FIXTURES / "leaky.x86.s").read_text())
        res = sets.analyze(self.dir, "myTest", write=False)
        text = sets.render(res)
        self.assertIn("VERDICT: FAIL", text)
        self.assertIn("do not splice", text)


if __name__ == "__main__":
    unittest.main()

class TestAnalyzeCli(unittest.TestCase):
    """The analyze subcommand end to end."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        (self.dir / "s.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.dir / "s.x86.s").write_text(X86_FIXTURE.read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def _cli(self, argv):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from f77port import cli
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    code = cli.main(argv)
                except SystemExit as exc:
                    code = exc.code
        finally:
            os.chdir(old)
        return code, out.getvalue(), err.getvalue()

    def test_analyze_ok(self):
        code, out, err = self._cli([
            "analyze", str(self.dir), "s",
            "--sun=-g -O -KPIC -DSYSV", "--no-prompt", "--json"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("VERDICT: PASS", out)
        self.assertIn('"verdict": "PASS"', out)
        self.assertTrue((self.dir / "s.new.x86.s").is_file())

    def test_analyze_help_lists_suffixes(self):
        code, out, _ = self._cli(["analyze", "--help"])
        self.assertEqual(code, 0)
        for token in ("sparc.f", "sparc.s", "x86.F", "x86.f",
                      "new.x86.s", "new.x86.o"):
            self.assertIn(token, out)
        # the tool does not write Fortran sources; do not advertise it
        self.assertNotIn("new.x86.f", out)

    def test_analyze_missing_set(self):
        code, _, err = self._cli([
            "analyze", str(self.dir), "ghost",
            "--sun=-g -O", "--no-prompt"])
        self.assertEqual(code, 2)
        self.assertIn("no files for set", err)

    def test_analyze_dry_run(self):
        code, out, _ = self._cli([
            "analyze", str(self.dir), "s",
            "--sun=-g -O", "--no-prompt", "--dry-run"])
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.dir.glob("*.new.x86.*")), [])


class TestSupportedCommand(unittest.TestCase):
    """Pin the exact invocation the air-gapped target machine uses.

    The user works from a checkout on an x86 box with both listings present,
    cd'd into the repo, and runs this verbatim on every iteration:

        uv run f77port analyze ./work trouble_sub --sun="-g -O" --fingerprint

    It has to keep producing one typed code and nothing else on stdout, because
    the whole feedback loop is retyping that line. These tests exist so a later
    refactor cannot quietly change the flag name, add noise to stdout, or make
    the command need a compiler it does not have.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.work = self.dir / "work"
        self.work.mkdir()
        # Both listings present: no compiler is needed or consulted.
        (self.work / "trouble_sub.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.work / "trouble_sub.x86.s").write_text(X86_FIXTURE.read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def _cli(self, argv):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from f77port import cli
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    code = cli.main(argv)
                except SystemExit as exc:
                    code = exc.code
        finally:
            os.chdir(old)
        return code, out.getvalue(), err.getvalue()

    def test_exact_supported_command(self):
        code, out, err = self._cli([
            "analyze", str(self.work), "trouble_sub",
            "--sun=-g -O", "--fingerprint"])
        self.assertEqual(code, 0, out + err)
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1,
                         f"expected exactly the code, got:\n{out}")
        code_text = lines[0]
        # 37 payload chars in 10 quads: nine full quads and a 1-char tail.
        self.assertRegex(code_text,
                         r"^[0-9A-Z]{4}(-[0-9A-Z]{4}){8}-[0-9A-Z]$")
        self.assertEqual(len(code_text), 46, code_text)

    def test_supported_command_needs_no_compiler(self):
        """The target machine may have no Fortran compiler at all."""
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from f77port import cli
        out = io.StringIO()
        with mock.patch("shutil.which", return_value=None):
            with redirect_stdout(out):
                code = cli.main([
                    "analyze", str(self.work), "trouble_sub",
                    "--sun=-g -O", "--fingerprint"])
        self.assertEqual(code, 0, out.getvalue())

    def test_plain_sun_flags_need_no_preset(self):
        """--sun alone must work; a preset must not be required."""
        code, out, err = self._cli([
            "analyze", str(self.work), "trouble_sub",
            "--sun=-g -O", "--fingerprint", "--no-prompt"])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("preset", out.lower())


class TestExitCodes(unittest.TestCase):
    """Pin the exit codes the README documents, so docs and code cannot drift."""

    FIX = pathlib.Path(__file__).parent / "fixtures"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        (self.dir / "ok.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.dir / "ok.x86.s").write_text(X86_FIXTURE.read_text())
        (self.dir / "bad.sparc.s").write_text(SPARC_FIXTURE.read_text())
        (self.dir / "bad.x86.s").write_text(
            (self.FIX / "leaky.x86.s").read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def _cli(self, argv):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from f77port import cli
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_analyze_pass_is_0(self):
        code, _, _ = self._cli(["analyze", str(self.dir), "ok",
                               "--sun=-g -O", "--no-prompt", "--dry-run"])
        self.assertEqual(code, 0)

    def test_analyze_fail_is_2(self):
        code, out, _ = self._cli(["analyze", str(self.dir), "bad",
                                 "--sun=-g -O", "--no-prompt", "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("VERDICT: FAIL", out)

    def test_analyze_missing_set_is_2(self):
        code, _, _ = self._cli(["analyze", str(self.dir), "ghost",
                               "--sun=-g -O", "--no-prompt"])
        self.assertEqual(code, 2)

    def test_analyze_missing_flags_is_5(self):
        # no --sun, no env, no config, not a tty
        import os
        os.environ.pop("F77PORT_SUN_FLAGS", None)
        code, _, err = self._cli(["analyze", str(self.dir), "ok", "--no-prompt"])
        self.assertEqual(code, 5)
        self.assertIn("configuration error", err)

    def test_normalize_unsupported_is_3(self):
        p = self.dir / "unsup.s"
        p.write_text("\tf:\n\tvfnmadd231sd\t%xmm0, %xmm1, %xmm2\n")
        code, _, _ = self._cli(["normalize", str(p), "--no-guard"])
        self.assertEqual(code, 3)

    def test_normalize_gate_refusal_is_4(self):
        code, _, err = self._cli(["normalize", str(self.FIX / "leaky.x86.s")])
        self.assertEqual(code, 4)
        self.assertIn("NOT written", err)
