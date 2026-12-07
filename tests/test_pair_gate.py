"""The ``pair`` gate's failure messages, and the numeric side of it.

The gate is the one place that decides whether a normalized listing is written.
Its messages are what a user reads when it refuses, so each reason is tested
with a report that actually carries it.

``Report.ok`` is derived from the listings, not settable, so each test builds a
real report from real text and then overrides only the field the message reads.
"""

from __future__ import annotations

import shutil

import pytest

from f77port import compare

SUN = "--sun=-g -O -KPIC -DSYSV"
F77 = """\
      SUBROUTINE S(A, N)
      REAL A(N)
      INTEGER N
      A(1) = A(1) + 1.0
      END
"""

def needs_gcc():
    return pytest.mark.skipif(
        shutil.which("gcc") is None or shutil.which("gfortran") is None,
        reason="needs gcc and gfortran")


def _clean_report(fixtures_dir):
    """The fixture pair, which is known to pass the gate.

    A hand-written one-liner does not: ``fadd`` on SPARC and ``addsd`` on x86
    classify into different classes, so the ratio check fails and the gate
    refuses. Using the real pair keeps the test about the message, not about
    the classifier.
    """
    return compare.build_report(
        (fixtures_dir / "sample.sparc.s").read_text(),
        (fixtures_dir / "sample.x86.s").read_text())


def _leaky_report(fixtures_dir):
    """The leaky fixture, which fails the gate and carries every message.

    It has an x87 op, an FMA, an inline transcendental, classes present on one
    side only, and a 0.5 share deviation -- so one report exercises every
    branch of the gate's explanation.
    """
    return compare.build_report(
        (fixtures_dir / "sample.sparc.s").read_text(),
        (fixtures_dir / "leaky.x86.s").read_text())


def _setup(tmp_path, fixtures_dir):
    src = tmp_path / "s.f"
    src.write_text(F77)
    spar = tmp_path / "s.sparc.s"
    shutil.copy(fixtures_dir / "sample.sparc.s", spar)
    return src, spar


class TestGateMessages:
    def test_empty_listing_is_named(self, tmp_path, run_cli, monkeypatch,
                                    fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        rep = compare.build_report("", "")
        assert rep.empty
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 4
        assert "no floating-point operations" in err

    def test_a_leak_is_named(self, tmp_path, run_cli, monkeypatch,
                             fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        rep = _leaky_report(fixtures_dir)
        assert not rep.ok
        assert rep.leaks.leaks
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 4
        assert "variance op present on x86" in err

    def test_classes_only_on_one_side_are_named(self, tmp_path, run_cli,
                                                monkeypatch, fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        rep = _leaky_report(fixtures_dir)
        assert rep.ratios.only_in_sparc
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 4
        assert "only on SPARC side" in err

    def test_a_large_share_deviation_is_named(self, tmp_path, run_cli,
                                              monkeypatch, fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        rep = _leaky_report(fixtures_dir)
        assert rep.ratios.worst_deviation > 0.25
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 4
        assert "share differs by" in err


class TestNumericSide:
    def test_no_reference_says_how_to_make_one(self, tmp_path, run_cli,
                                               monkeypatch, fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        rep = _clean_report(fixtures_dir)
        assert rep.ok
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")
        code, out, _ = run_cli(["pair", str(src), str(spar), SUN])
        assert "no reference at" in out
        assert "f77port numeric" in out

    def test_a_probe_that_cannot_be_built_is_reported(self, tmp_path, run_cli,
                                                      monkeypatch,
                                                      fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        (tmp_path / "s.numprobe.sparc.txt").write_text("case1 A 1.0\n")
        rep = _clean_report(fixtures_dir)
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")

        from f77port import numeric
        monkeypatch.setattr(numeric, "check", lambda *a, **k: None)
        code, out, _ = run_cli(["pair", str(src), str(spar), SUN])
        assert "could not be built here" in out

    def test_a_numeric_mismatch_is_flagged(self, tmp_path, run_cli, monkeypatch,
                                           fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)
        (tmp_path / "s.numprobe.sparc.txt").write_text("case1 A 1.0\n")
        rep = _clean_report(fixtures_dir)
        monkeypatch.setattr(compare, "build_report", lambda *a, **k: rep)
        monkeypatch.setattr("shutil.which", lambda _: "/bin/true")

        from f77port import numeric

        class Bad:
            ok = False

        monkeypatch.setattr(numeric, "check", lambda *a, **k: Bad())
        monkeypatch.setattr(numeric, "format_result", lambda r: "numeric: DIFF")
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert "the numeric result is the accuracy measure" in err


class TestAssembleFailure:
    @needs_gcc()
    def test_a_failed_assemble_exits_1(self, tmp_path, run_cli, monkeypatch,
                                       fixtures_dir):
        src, spar = _setup(tmp_path, fixtures_dir)

        from f77port import normalize

        class Result:
            unsupported = ""
            verify = None
            text = "\tthis is not assembly\n"

        monkeypatch.setattr(normalize, "normalize", lambda *a, **k: Result())
        code, _, err = run_cli(["pair", str(src), str(spar), SUN, "--compile"])
        assert code == 1
        assert "assembling normalized output failed" in err
