"""The set workflow end to end, plus the invocation the target machine uses.

The air-gapped support command is pinned here: a later refactor must not change
its flag name, add noise to stdout, or make it need a compiler. The whole
feedback loop is retyping that one line.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from f77port import cli

SUN = "--sun=-g -O -KPIC -DSYSV"

SAX_F = (pathlib.Path(__file__).parent / "fixtures" / "saxpy.f").read_text()


def touch(d, *names):
    for n in names:
        (d / n).write_text("! x\n")


@pytest.fixture
def setdir(tmp_path, fixtures_dir):
    """A complete, passing set named t."""
    d = tmp_path / "s"
    d.mkdir()
    (d / "t.sparc.s").write_text((fixtures_dir / "sample.sparc.s").read_text())
    (d / "t.x86.s").write_text((fixtures_dir / "sample.x86.s").read_text())
    return d


@pytest.fixture
def leaky_set(tmp_path, fixtures_dir):
    d = tmp_path / "s"
    d.mkdir()
    (d / "t.sparc.s").write_text((fixtures_dir / "sample.sparc.s").read_text())
    (d / "t.x86.s").write_text((fixtures_dir / "leaky.x86.s").read_text())
    return d


class TestNaming:
    def test_finds_all_six_positions(self, tmp_path):
        from f77port import sets
        touch(tmp_path, "t.sparc.f", "t.sparc.F", "t.sparc.s",
              "t.x86.f", "t.x86.F", "t.x86.s")
        assert len(sets.discover(tmp_path, "t").found) == 6

    def test_partial_set_leaves_the_rest_none(self, tmp_path):
        from f77port import sets
        touch(tmp_path, "t.sparc.s", "t.x86.f")
        f = sets.discover(tmp_path, "t")
        assert sorted(f.found) == ["sparc.s", "x86.f"]
        assert f.x86_asm is None and f.x86_source is not None

    def test_lowercase_source_preferred_over_uppercase(self, tmp_path):
        from f77port import sets
        touch(tmp_path, "t.x86.f", "t.x86.F")
        assert sets.discover(tmp_path, "t").x86_source.name == "t.x86.f"

    def test_output_names_are_fixed(self, tmp_path):
        from f77port import sets
        touch(tmp_path, "t.sparc.s")
        f = sets.discover(tmp_path, "t")
        assert f.out("s").name == "t.new.x86.s"
        assert f.out("o").name == "t.new.x86.o"


class TestAnalyzeSet:
    def test_pass_writes_a_guarded_listing(self, setdir):
        from f77port import sets
        res = sets.analyze(setdir, "t")
        assert res.verdict == "PASS", res.problems
        text = res.new_asm.read_text()
        assert "stmxcsr" in text
        assert "f77port normalized assembly" in text
        assert "t.sparc.s" in text

    def test_inputs_are_never_modified(self, setdir, fixtures_dir):
        from f77port import sets
        original = (setdir / "t.x86.s").read_text()
        sets.analyze(setdir, "t")
        assert (setdir / "t.x86.s").read_text() == original

    def test_the_guard_adds_integer_instructions(self, setdir):
        from f77port import sets
        res = sets.analyze(setdir, "t", write=False)
        before, after = res.diffs["int"]
        assert after > before

    def test_leak_problems_name_the_operations(self, leaky_set):
        from f77port import sets
        res = sets.analyze(leaky_set, "t", write=False)
        assert res.verdict == "FAIL"
        blob = " ".join(res.problems)
        assert "fma" in blob and "x87" in blob

    def test_missing_sparc_recipe_omits_xarch(self, tmp_path):
        """The target build has no -xarch; suggesting v9 would change word size."""
        from f77port import sets
        (tmp_path / "t.x86.f").write_text(SAX_F)
        with pytest.raises(sets.SetError) as exc:
            sets.analyze(tmp_path, "t")
        msg = str(exc.value)
        assert "missing t.sparc.s" in msg
        # Sun f77 rejects -S and Solaris has no objdump: compile then dis.
        assert "-c t.f -o t.o" in msg
        assert "dis t.o" in msg
        assert "-S t.f" not in msg
        assert "-xarch=v9" not in msg


class TestRenderWording:
    def test_pass_states_what_was_checked(self, setdir):
        """It checked the op mix and the verify gate -- not that it ran the code."""
        from f77port import sets
        text = sets.render(sets.analyze(setdir, "t"))
        assert "set 't'" in text and "VERDICT: PASS" in text
        assert "operation mix matches" in text
        assert "passed verification" in text
        assert "transcendental" in text

    def test_fail_tells_you_not_to_splice(self, leaky_set):
        from f77port import sets
        text = sets.render(sets.analyze(leaky_set, "t", write=False))
        assert "VERDICT: FAIL" in text and "do not splice" in text


class TestAnalyzeCli:
    def test_pass_prints_json_only(self, setdir, run_cli):
        """--json means the document is the whole of stdout. Printing the
        human report first made the output unparseable."""
        code, out, err = run_cli(["analyze", str(setdir), "t", SUN, "--json"])
        assert code == 0, out + err
        assert "VERDICT: PASS" not in out
        assert '"verdict": "PASS"' in out
        assert (setdir / "t.new.x86.s").is_file()

    def test_pass_prints_the_report_without_json(self, setdir, run_cli):
        code, out, err = run_cli(["analyze", str(setdir), "t", SUN])
        assert code == 0, out + err
        assert "VERDICT: PASS" in out

    def test_help_documents_the_suffix_convention(self, run_cli):
        code, out, _ = run_cli(["analyze", "--help"])
        assert code == 0
        for token in ("sparc.f", "sparc.s", "x86.F", "x86.f",
                      "new.x86.s", "new.x86.o"):
            assert token in out
        # It never writes Fortran sources; do not advertise that.
        assert "new.x86.f" not in out

    def test_dry_run_writes_nothing(self, setdir, run_cli):
        code, out, _ = run_cli(["analyze", str(setdir), "t", SUN, "--dry-run"])
        assert code == 0, out
        assert list(setdir.glob("*.f77port.*")) == []


class TestSupportedCommand:
    """The exact invocation typed on the air-gapped target machine.

        uv run f77port analyze ./work trouble_sub --sun="-g -O" --fingerprint

    It must produce one typed code and nothing else on stdout, because the whole
    feedback loop is retyping that line.
    """

    def _work(self, tmp_path, fixtures_dir):
        w = tmp_path / "work"
        w.mkdir()
        (w / "trouble_sub.sparc.s").write_text(
            (fixtures_dir / "sample.sparc.s").read_text())
        (w / "trouble_sub.x86.s").write_text(
            (fixtures_dir / "sample.x86.s").read_text())
        return w

    def test_emits_exactly_one_50_char_code(self, tmp_path, run_cli,
                                            fixtures_dir):
        work = self._work(tmp_path, fixtures_dir)
        code, out, err = run_cli(["analyze", str(work), "trouble_sub",
                                  "--sun=-g -O", "--fingerprint"])
        assert code == 0, out + err
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        assert len(lines) == 1, f"expected only the code, got:\n{out}"
        assert re.fullmatch(r"[0-9A-Z]{4}(-[0-9A-Z]{4}){9}", lines[0])
        assert len(lines[0]) == 49

    def test_needs_no_compiler(self, tmp_path, run_cli, fixtures_dir,
                               monkeypatch):
        """The target machine may have no Fortran compiler at all."""
        work = self._work(tmp_path, fixtures_dir)
        monkeypatch.setattr("shutil.which", lambda _: None)
        code, out, _ = run_cli(["analyze", str(work), "trouble_sub",
                                "--sun=-g -O", "--fingerprint"])
        assert code == 0
        assert re.fullmatch(r"\S{49}", out.strip())

    def test_sun_flags_alone_are_enough(self, tmp_path, run_cli, fixtures_dir):
        work = self._work(tmp_path, fixtures_dir)
        code, out, err = run_cli(["analyze", str(work), "trouble_sub",
                                  "--sun=-g -O", "--fingerprint", "--no-prompt"])
        assert code == 0, out + err
        assert "preset" not in out.lower()


class TestDocumentedExitCodes:
    """Pin the codes the README documents so docs and code cannot drift."""

    def test_pass_is_0(self, setdir, run_cli):
        assert run_cli(["analyze", str(setdir), "t", SUN,
                        "--dry-run"])[0] == 0

    def test_fail_is_2(self, leaky_set, run_cli):
        code, out, _ = run_cli(["analyze", str(leaky_set), "t", SUN,
                                "--dry-run"])
        assert code == 2 and "VERDICT: FAIL" in out

    def test_missing_set_is_2(self, setdir, run_cli):
        assert run_cli(["analyze", str(setdir), "ghost", SUN])[0] == 2

    def test_missing_flags_is_5(self, setdir, run_cli, monkeypatch):
        monkeypatch.delenv("F77PORT_SUN_FLAGS", raising=False)
        code, _, err = run_cli(["analyze", str(setdir), "t", "--no-prompt"])
        assert code == 5
        assert "configuration error" in err

    def test_normalize_unsupported_is_3(self, tmp_path, run_cli):
        p = tmp_path / "unsup.s"
        p.write_text("\tf:\n\tvfnmadd231sd\t%xmm0, %xmm1, %xmm2\n")
        assert run_cli(["normalize", str(p), "--no-guard"])[0] == 3

    def test_normalize_gate_refusal_is_4(self, run_cli, fixtures_dir):
        code, _, err = run_cli(["normalize",
                                str(fixtures_dir / "leaky.x86.s")])
        assert code == 4 and "NOT written" in err


def test_cli_main_is_importable():
    assert callable(cli.main)