"""Shared pytest fixtures.

The old ``tests/support.py`` helpers existed to guard against two failures that
made the suite unpleasant to run: a command that blocked on terminal input, and
a suite that quietly grew slow. Both are expressed here as fixtures so a test
opts in by naming them, instead of every test class repeating setUp/tearDown.
"""

from __future__ import annotations

import contextlib
import io
import os
import pathlib
import sys

import pytest

FIXTURES = pathlib.Path(__file__).parent / "tests" / "fixtures"

#: The Sun f77 flag list the target machine uses. One definition, because a
#: test that spells it differently is testing a different compiler.
SUN_FLAGS = "-g -O -KPIC -DSYSV"
SUN = f"--sun={SUN_FLAGS}"


@pytest.fixture
def fixtures_dir() -> pathlib.Path:
    """Directory holding the sample listings and sources."""
    return FIXTURES


@pytest.fixture
def detached_stdin():
    """Make ``sys.stdin`` report "not a terminal" for the duration.

    The CLI only prompts when ``sys.stdin.isatty()`` is true, so this makes the
    interactive path unreachable without changing any command's arguments. A
    test that reaches ``input()`` would block on a real terminal and hang the
    whole suite.
    """
    @contextlib.contextmanager
    def _detached():
        real = sys.stdin
        sys.stdin = io.StringIO("")
        try:
            yield
        finally:
            sys.stdin = real

    with _detached():
        yield _detached


@pytest.fixture
def run_cli(detached_stdin):
    """Invoke ``f77port.cli.main`` in-process; returns (code, stdout, stderr).

    stdin is detached and the working directory is restored afterwards, so a
    test can change directory without leaking that change into the next one.
    """
    from contextlib import redirect_stderr, redirect_stdout

    from f77port import cli

    def _run(argv, cwd=None):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        try:
            if cwd is not None:
                os.chdir(cwd)
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    code = cli.main(argv)
                except SystemExit as exc:
                    code = exc.code
        finally:
            os.chdir(old)
        return code, out.getvalue(), err.getvalue()

    return _run


@pytest.fixture
def work_dir(tmp_path) -> pathlib.Path:
    """A directory holding a SPARC listing and an x86 listing, nothing else."""
    d = tmp_path / "work"
    d.mkdir()
    (d / "s.sparc.s").write_text((FIXTURES / "sample.sparc.s").read_text())
    (d / "s.x86.s").write_text((FIXTURES / "sample.x86.s").read_text())
    return d