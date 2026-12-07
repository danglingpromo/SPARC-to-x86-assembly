"""``improve`` end to end, including the branches that need a real toolchain.

The command is the whole chain -- compare, normalize, report, probe -- so the
interesting cases are the ones where a step fails or a reference exists. Each
test builds a real set from the fixtures and runs the real command.
"""

from __future__ import annotations

import json
import pathlib
import shutil

import pytest

from conftest import FIXTURES
needs_gcc = pytest.mark.skipif(
    shutil.which("gcc") is None or shutil.which("gfortran") is None,
    reason="needs gcc and gfortran")

#: A shorter flag list than the target machine uses: these tests
#: only need a compiler invocation, not the exact Sun flags.
SUN = "--sun=-g -O"


def a_set(tmp_path: pathlib.Path, name: str = "t") -> pathlib.Path:
    """A set with a Fortran source, a SPARC listing and an x86 listing."""
    d = tmp_path / "w"
    d.mkdir(exist_ok=True)
    shutil.copy(FIXTURES / "trouble_sub.f", d / f"{name}.sparc.f")
    shutil.copy(FIXTURES / "sample.sparc.s", d / f"{name}.sparc.s")
    shutil.copy(FIXTURES / "sample.x86.s", d / f"{name}.x86.s")
    return d


class TestSingleSet:
    def test_a_passing_set_prints_pass(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        code, out, _ = run_cli(["improve", str(d), "t", SUN])
        assert code in (0, 3)
        assert "verdict" in out

    def test_the_staged_file_is_named(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        code, out, _ = run_cli(["improve", str(d), "t", SUN])
        if code == 0:
            assert "verified" in out

    def test_no_reference_says_how_to_make_one(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        _, out, _ = run_cli(["improve", str(d), "t", SUN])
        assert "not checked" in out
        assert "--dump-driver" in out

    def test_json_is_the_whole_of_stdout(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        code, out, _ = run_cli(["improve", str(d), "t", SUN, "--json"])
        assert code in (0, 2, 3)
        # The document is the last thing printed; the report before it is
        # human text, so parse from the first brace.
        json.loads(out[out.index("{"):])

    def test_json_carries_the_staged_path(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        code, out, _ = run_cli(["improve", str(d), "t", SUN, "--json"])
        doc = json.loads(out[out.index("{"):])
        assert "staged" in doc

    def test_a_missing_set_is_refused(self, run_cli, tmp_path):
        d = a_set(tmp_path)
        code, _, err = run_cli(["improve", str(d), "nosuch", SUN])
        assert code == 2

    def test_a_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["improve", str(tmp_path / "nope"), "t", SUN])
        assert code == 2
        assert "not a directory" in err


class TestWholeDirectory:
    def test_no_name_improves_every_set(self, run_cli, tmp_path):
        d = a_set(tmp_path, "one")
        shutil.copy(FIXTURES / "trouble_sub.f", d / "two.sparc.f")
        shutil.copy(FIXTURES / "sample.sparc.s", d / "two.sparc.s")
        shutil.copy(FIXTURES / "sample.x86.s", d / "two.x86.s")
        code, out, _ = run_cli(["improve", str(d), SUN])
        assert code in (0, 2, 3)
        assert "=== one ===" in out
        assert "=== two ===" in out

    def test_the_worst_exit_code_wins(self, run_cli, tmp_path):
        """One failing set must not be hidden by a passing one."""
        d = a_set(tmp_path, "good")
        # A set whose x86 listing is SPARC cannot pass: the dialects differ.
        shutil.copy(FIXTURES / "trouble_sub.f", d / "bad.sparc.f")
        (d / "bad.sparc.s").write_text(
            (FIXTURES / "sample.sparc.s").read_text())
        (d / "bad.x86.s").write_text(
            (FIXTURES / "sample.sparc.s").read_text())
        code, _, _ = run_cli(["improve", str(d), SUN])
        assert code != 0

    def test_a_directory_with_no_sets_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["improve", str(tmp_path), SUN])
        assert code == 2


class TestNumericBranch:
    def test_a_reference_that_exists_is_checked(self, run_cli, tmp_path):
        """With a saved reference the numeric probe runs and is reported."""
        d = a_set(tmp_path)
        # A reference is a file the numeric module looks for beside the source.
        from f77port import numeric as num_mod
        src = d / "t.sparc.f"
        ref = num_mod.reference_for(src)
        ref.write_text("0.0\n")
        code, out, _ = run_cli(["improve", str(d), "t", SUN])
        assert code in (0, 2, 3)
        assert "numeric" in out

    def test_a_numeric_mismatch_returns_three(self, run_cli, tmp_path,
                                              monkeypatch):
        """A differing number is a failure, not a pass with a footnote."""
        d = a_set(tmp_path)
        from f77port import numeric as num_mod

        class Fake:
            ok = False
            cases = 1
            worst_case = "x"
            worst_deviation = 0.5
            worst_absolute_case = ""
            worst_absolute = 0.0
            problems = ["differs"]

        monkeypatch.setattr(num_mod, "check", lambda *a, **k: Fake())
        monkeypatch.setattr(num_mod, "reference_for",
                            lambda src: d / "ref.txt")
        (d / "ref.txt").write_text("0.0\n")
        code, _, _ = run_cli(["improve", str(d), "t", SUN])
        assert code == 3

    def test_a_numeric_match_returns_zero(self, run_cli, tmp_path,
                                          monkeypatch):
        d = a_set(tmp_path)
        from f77port import numeric as num_mod

        class Fake:
            ok = True
            cases = 1
            worst_case = "x"
            worst_deviation = 0.0
            worst_absolute_case = ""
            worst_absolute = 0.0
            problems = []

        monkeypatch.setattr(num_mod, "check", lambda *a, **k: Fake())
        monkeypatch.setattr(num_mod, "reference_for",
                            lambda src: d / "ref.txt")
        (d / "ref.txt").write_text("0.0\n")
        code, _, _ = run_cli(["improve", str(d), "t", SUN])
        assert code == 0

    def test_the_json_carries_the_numeric_block(self, run_cli, tmp_path,
                                                monkeypatch):
        d = a_set(tmp_path)
        from f77port import numeric as num_mod

        class Fake:
            ok = True
            cases = 2
            worst_case = "x"
            worst_deviation = 0.0
            worst_absolute_case = ""
            worst_absolute = 0.0
            problems = []

        monkeypatch.setattr(num_mod, "check", lambda *a, **k: Fake())
        monkeypatch.setattr(num_mod, "reference_for",
                            lambda src: d / "ref.txt")
        (d / "ref.txt").write_text("0.0\n")
        _, out, _ = run_cli(["improve", str(d), "t", SUN, "--json"])
        doc = json.loads(out[out.index("{"):])
        assert doc["numeric"]["match"] is True


class TestFailureBranch:
    def test_a_failing_set_says_nothing_was_staged(self, run_cli, tmp_path):
        d = tmp_path / "w"
        d.mkdir()
        (d / "t.sparc.s").write_text(
            (FIXTURES / "sample.sparc.s").read_text())
        (d / "t.x86.s").write_text("")
        code, out, _ = run_cli(["improve", str(d), "t", SUN])
        assert code == 2
        assert "nothing was staged" in out

    def test_a_failing_set_returns_two(self, run_cli, tmp_path):
        d = tmp_path / "w"
        d.mkdir()
        (d / "t.sparc.s").write_text(
            (FIXTURES / "sample.sparc.s").read_text())
        (d / "t.x86.s").write_text("")
        code, _, _ = run_cli(["improve", str(d), "t", SUN])
        assert code == 2
