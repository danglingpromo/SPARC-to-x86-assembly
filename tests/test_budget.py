"""The CLI must never block waiting for terminal input.

There used to be a whole-suite timing test here that re-ran ``unittest
discover`` in a subprocess. Do not bring it back: it recursed (the inner run
collected this file too), so the suite never terminated and ate CPU until
killed. A suite that hangs is worse than one that is slow. Timing is checked
out-of-band instead, with ``time`` around a normal run.
"""

from __future__ import annotations

import sys


def test_flag_prompt_unreachable_without_a_tty(run_cli):
    """With stdin detached, a command needing flags must fail, not prompt.

    ``_interactive_prompt`` reads ``input()``, which blocks on a real terminal.
    Exit 5 is the documented non-interactive configuration error; anything else
    means the interactive path was taken.
    """
    code, _, err = run_cli(["flags"])
    assert code == 5, f"expected 5, got {code}: {err}"
    assert "not a terminal" in err


def test_detached_stdin_restores_the_real_one(detached_stdin):
    real = sys.stdin
    with detached_stdin():
        assert sys.stdin is not real
        assert not sys.stdin.isatty()