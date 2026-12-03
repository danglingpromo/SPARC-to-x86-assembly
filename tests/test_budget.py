"""Guards for one failure mode: a test that blocks on terminal input.

There used to be a whole-suite timing test here that re-ran `unittest discover`
in a subprocess. Do not bring it back: it recurses (the inner run collects this
file too), so the suite never terminates and eats CPU until killed. A suite that
hangs is worse than one that is slow.

Timing is checked out-of-band instead, with `time` around a normal run.
"""

from __future__ import annotations

import io
import unittest

from f77port import cli
from .support import detached_stdin


class TestNoInteractiveHang(unittest.TestCase):
    """The CLI must never block on stdin while driven in-process by a test."""

    def test_flag_prompt_unreachable_without_a_tty(self):
        """With stdin detached, a command needing flags must fail, not prompt.

        ``_interactive_prompt`` reads ``input()``, which would block on a real
        terminal. This asserts the non-interactive path is what a test gets.
        """
        import tempfile
        import os

        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                out, err = io.StringIO(), io.StringIO()
                from contextlib import redirect_stdout, redirect_stderr
                with detached_stdin(), redirect_stdout(out), redirect_stderr(err):
                    code = cli.main(["flags"])
                # Exit 5 = configuration error, which is the documented
                # non-interactive failure. Anything else means it prompted.
                self.assertEqual(code, 5, f"expected 5, got {code}: {err.getvalue()}")
                self.assertIn("not a terminal", err.getvalue())
            finally:
                os.chdir(cwd)

    def test_detached_stdin_restores_the_real_one(self):
        import sys

        real = sys.stdin
        with detached_stdin():
            self.assertIsNot(sys.stdin, real)
            self.assertFalse(sys.stdin.isatty())
        self.assertIs(sys.stdin, real)