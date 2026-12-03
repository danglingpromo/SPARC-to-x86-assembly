"""End-to-end CLI behaviour: exit codes and the text a user reads."""

from __future__ import annotations

import pytest


def test_flags_string_form(run_cli):
    code, out, _ = run_cli(["flags", "--sun=-g -O -KPIC -DSYSV"])
    assert code == 0
    for flag in ("-ffp-contract=off", "-fPIC", "-DSYSV"):
        assert flag in out


def test_compare_ok(run_cli, fixtures_dir):
    code, out, _ = run_cli(["compare",
                            str(fixtures_dir / "sample.sparc.s"),
                            str(fixtures_dir / "sample.x86.s"),
                            "--strict"])
    assert code == 0, out
    assert "ratio check" in out
    assert "no FMA / x87 / packed" in out


@pytest.mark.parametrize("x86_file,reason", [
    ("leaky.x86.s", "variance leak must fail --strict"),
])
def test_compare_strict_fails(run_cli, fixtures_dir, x86_file, reason):
    code, _, _ = run_cli(["compare",
                          str(fixtures_dir / "sample.sparc.s"),
                          str(fixtures_dir / x86_file), "--strict"])
    assert code == 2, reason


@pytest.mark.parametrize("args,expect_in_stderr", [
    (["normalize", "leaky.x86.s"], "NOT written"),
    # the file has an FMA the tool can split, plus x87 it cannot remove
    (["normalize", "leaky.x86.s", "--no-guard"], None),
])
def test_normalize_refuses(run_cli, fixtures_dir, args, expect_in_stderr):
    argv = [a if a != "leaky.x86.s" else str(fixtures_dir / a) for a in args]
    code, _, err = run_cli(argv)
    assert code == 4
    if expect_in_stderr:
        assert expect_in_stderr in err
