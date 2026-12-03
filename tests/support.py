"""Shared test guards.

Two failure modes this module prevents, both seen in practice:

* **A hanging test.** ``run_cli`` drives ``cli.main()`` in-process, so a command
  that reaches the interactive flag prompt reads the real terminal and blocks
  forever. That is fine when the suite runs in CI (stdin is not a TTY) but hangs
  when a developer runs it from a shell. Every in-process CLI call therefore runs
  with stdin detached and ``--no-prompt`` implied.

* **A slow suite.** The whole suite is expected to finish in a few seconds so it
  stays runnable on slow machines. ``time_budget`` fails a test that exceeds it
  rather than letting one quietly regress into minutes.
"""

from __future__ import annotations

import contextlib
import io
import unittest

#: Nothing in this suite has any reason to take longer than this.
MODULE_BUDGET_S = 30.0

#: Whole-suite budget, asserted by test_budget.
SUITE_BUDGET_S = 60.0


@contextlib.contextmanager
def detached_stdin():
    """Make ``sys.stdin`` report "not a terminal" for the duration.

    The CLI only prompts when ``sys.stdin.isatty()`` is true, so this makes the
    interactive path unreachable without changing any command's arguments.
    """
    import sys

    real = sys.stdin
    sys.stdin = io.StringIO("")
    try:
        yield
    finally:
        sys.stdin = real


def time_budget(case: unittest.TestCase, seconds: float):
    """Context manager failing the test if the block exceeds *seconds*."""
    import time

    @contextlib.contextmanager
    def _budget():
        start = time.perf_counter()
        yield
        elapsed = time.perf_counter() - start
        if elapsed > seconds:
            case.fail(f"block took {elapsed:.2f}s, budget {seconds:.0f}s")

    return _budget()