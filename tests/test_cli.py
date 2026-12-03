import io
import pathlib
import unittest
from contextlib import redirect_stdout, redirect_stderr

from f77port import cli
from .support import detached_stdin

FIX = pathlib.Path(__file__).parent / "fixtures"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    # stdin detached: cli.main() runs in-process, so a command that reaches the
    # interactive flag prompt would otherwise read the terminal and hang.
    with detached_stdin(), redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:  # argparse errors
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestCli(unittest.TestCase):
    def test_flags_string_form(self):
        code, out, _ = run_cli(["flags", "--sun=-g -O -KPIC -DSYSV"])
        self.assertEqual(code, 0)
        self.assertIn("-ffp-contract=off", out)
        self.assertIn("-fPIC", out)
        self.assertIn("-DSYSV", out)

    def test_compare_ok(self):
        code, out, _ = run_cli(["compare",
                                str(FIX / "sample.sparc.s"),
                                str(FIX / "sample.x86.s"),
                                "--strict"])
        self.assertEqual(code, 0, out)
        self.assertIn("ratio check", out)
        self.assertIn("no FMA / x87 / packed", out)

    def test_compare_leak_strict_fails(self):
        code, out, _ = run_cli(["compare",
                                str(FIX / "sample.sparc.s"),
                                str(FIX / "leaky.x86.s"),
                                "--strict"])
        self.assertEqual(code, 2)

    def test_normalize_leaky_refuses(self):
        code, _, err = run_cli(["normalize", str(FIX / "leaky.x86.s")])
        self.assertEqual(code, 4)
        self.assertIn("NOT written", err)

    def test_normalize_refuses_unsupported_fma(self):
        code, _, err = run_cli(["normalize", str(FIX / "leaky.x86.s"),
                                "--no-guard"])
        # the file has an FMA the tool can split, plus x87 it cannot remove
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()