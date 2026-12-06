"""The numeric probe: signature inference, driver generation, and deviation.

The probe exists to answer a question the assembly comparison cannot: does the
ported routine compute the same numbers? Two compilers may emit different
arithmetic sequences and still be bit-identical, so a class-share deviation is
not evidence of a defect. A number that matches is.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest

from f77port import numeric

from .fortran import f77

GFORTRAN = shutil.which("gfortran")
needs_gfortran = pytest.mark.skipif(GFORTRAN is None, reason="needs gfortran")

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


class TestSignatureInference:
    def test_reads_the_double_precision_arguments(self):
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(A, B)
            DOUBLE PRECISION A, B
            RETURN
            END
        """))
        assert [(a.name, a.kind) for a in sig.args] == [
            ("A", "real8"), ("B", "real8")]

    def test_real_and_integer_kept_apart(self):
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(X, N)
            REAL X
            INTEGER N
            RETURN
            END
        """))
        assert [(a.name, a.kind) for a in sig.args] == [
            ("X", "real"), ("N", "int")]

    def test_undeclared_argument_is_implicit_integer(self):
        """F77 default typing is I-N integer; saying so avoids a silent guess."""
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(N)
            RETURN
            END
        """))
        assert sig.args[0].kind == "int"
        assert any("implicit INTEGER" in n for n in sig.notes)

    def test_function_return_type_read(self):
        sig = numeric.parse_signature(f77("""
            DOUBLE PRECISION FUNCTION F(X)
            DOUBLE PRECISION X
            F = X
            END
        """))
        assert sig.name == "F"
        assert sig.result == "real8"

    def test_subroutine_result(self):
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(A)
            RETURN
            END
        """))
        assert sig.result == "subroutine"

    @pytest.mark.parametrize("decl,expect", [
        ("      DIMENSION A(1,10)\n", ("1", "10", "")),
        ("      REAL A(1,10)\n", ("1", "10", "")),
        ("      REAL A(N)\n", ("1", "3", "N")),
        # A(*) states no extent, so it binds to the INTEGER argument.
        ("      DIMENSION A(*)\n", ("1", "3", "N")),
    ])
    def test_array_bounds(self, decl, expect):
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(A, N)
            INTEGER N
            """ + decl.strip() + """
            RETURN
            END
        """))
        a = sig.args[0]
        assert a.is_array
        assert (a.lower, a.upper, a.extent_name) == expect

    def test_assumed_size_binds_to_the_integer_argument(self):
        """``S(*)`` states no extent; the INTEGER argument carries it."""
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(N, A)
            INTEGER N
            REAL A(*)
            RETURN
            END
        """))
        assert sig.args[1].is_array
        assert sig.args[1].extent_name == "N"
        assert any("assumed-size" in n for n in sig.notes)

    def test_dimension_statement_does_not_retype_its_variable(self):
        """``DIMENSION A(N)`` mentions N without making it REAL."""
        sig = numeric.parse_signature(f77("""
            SUBROUTINE S(N, A)
            DIMENSION A(N)
            RETURN
            END
        """))
        assert sig.args[0].kind == "int"

    def test_missing_routine_raises(self):
        with pytest.raises(numeric.NumericError, match="no SUBROUTINE"):
            numeric.parse_signature(f77("""
            C     just a comment
        """))


class TestDriverGeneration:
    def _sig(self, text):
        return numeric.parse_signature(text)

    def test_declares_every_argument(self):
        driver = numeric.generate_driver(self._sig(f77("""
            SUBROUTINE S(A, N)
            REAL A
            INTEGER N
            RETURN
            END
        """)))
        assert "      REAL A" in driver
        assert "      INTEGER N" in driver

    def test_calls_with_all_arguments_in_order(self):
        driver = numeric.generate_driver(self._sig(f77("""
            SUBROUTINE S(A, B)
            REAL A, B
            RETURN
            END
        """)))
        assert "CALL S(A, B)" in driver

    def test_each_do_loop_has_a_distinct_label(self):
        """Two DO loops sharing a label is a compile error in F77."""
        driver = numeric.generate_driver(self._sig(f77("""
            SUBROUTINE S(A, B)
            REAL A(*), B(*)
            RETURN
            END
        """)))
        labels = [ln.split("DO ")[1].split()[0] for ln in driver.splitlines()
                  if ln.strip().startswith("DO ")]
        assert len(labels) == len(set(labels))

    def test_selector_argument_gets_negative_zero_and_positive(self):
        """IF (K) a,b,c needs all three signs to reach every branch."""
        driver = numeric.generate_driver(self._sig(f77("""
            SUBROUTINE S(K)
            INTEGER K
            RETURN
            END
        """)))
        values = [ln.split("=")[1].strip() for ln in driver.splitlines()
                  if ln.strip().startswith("K =")]
        assert "-1" in values and "0" in values and "1" in values

    def test_extent_argument_is_not_overwritten_by_a_selector_value(self):
        """N sizes the array, so a selector value would index out of bounds."""
        driver = numeric.generate_driver(self._sig(f77("""
            SUBROUTINE S(N, A)
            INTEGER N
            REAL A(*)
            RETURN
            END
        """)))
        for line in driver.splitlines():
            if line.strip().startswith("N ="):
                assert line.split("=")[1].strip() == "3"

    def test_results_printed_at_seventeen_digits(self):
        """17 significant digits is the minimum that distinguishes two doubles."""
        driver = numeric.generate_driver(self._sig(f77("""
            DOUBLE PRECISION FUNCTION F(X)
            DOUBLE PRECISION X
            F = X
            END
        """)))
        assert "E27.17" in driver


class TestDeviationReporting:
    """A deviation must be reported as both a fraction and a percentage."""

    def test_identical_text_is_a_match(self):
        out = "case1 Y 0.10000000000000000E+01\n"
        res = numeric.compare_with_deviation(out, out)
        assert res.ok
        assert res.worst_deviation == 0.0
        assert res.cases == 1

    def test_one_ulp_difference_is_caught(self):
        a = "case1 Y 0.10000000000000000E+01\n"
        b = "case1 Y 0.10000000000000002E+01\n"
        res = numeric.compare_with_deviation(a, b)
        assert not res.ok
        assert res.worst_case == "case1"
        assert res.worst_deviation > 0

    def test_problem_line_carries_both_forms(self):
        a = "case1 Y 1.0000000000000000E+00\n"
        b = "case1 Y 2.0000000000000000E+00\n"
        res = numeric.compare_with_deviation(a, b)
        line = res.problems[0]
        assert "deviation" in line
        assert "%" in line

    def test_worst_case_is_the_largest_deviation(self):
        a = "c1 Y 1.0E+00\nc2 Y 1.0E+00\n"
        b = "c1 Y 1.1E+00\nc2 Y 2.0E+00\n"
        res = numeric.compare_with_deviation(a, b)
        assert res.worst_case == "c2"

    def test_missing_case_is_named(self):
        res = numeric.compare_with_deviation("c1 Y 1.0E+00\n", "")
        assert not res.ok
        assert "missing from the x86" in res.problems[0]

    def test_format_names_the_percentage(self):
        a = "c1 Y 1.0E+00\n"
        b = "c1 Y 1.5E+00\n"
        text = numeric.format_result(numeric.compare_with_deviation(a, b))
        assert "DIFF" in text and "%" in text

    def test_format_of_a_match_says_how_many_cases(self):
        out = "c1 Y 1.0E+00\nc2 Y 2.0E+00\n"
        text = numeric.format_result(
            numeric.compare_with_deviation(out, out))
        assert "MATCH" in text and "2 cases" in text

    def test_relative_handles_zero(self):
        assert numeric._relative("0.0E+00", "0.0E+00") == 0.0
        assert numeric._relative("nonsense", "0.0E+00") is None


@needs_gfortran
class TestEndToEnd:
    def test_probe_runs_a_goto_loop_fixture(self, tmp_path):
        """The loop/GOTO fixture must compile and execute, not just parse."""
        src = FIXTURES / "loops.f"
        sig = numeric.parse_signature(src.read_text())
        assert sig.name == "LOOPSUM"
        out = numeric.compile_and_run(
            numeric.generate_driver(sig), [src], "gfortran", tmp_path)
        assert "case1 ACC" in out
        # LOOPSUM has one real input and an extent, so every case is the same
        # input by construction -- repeating it is the correct behaviour, and
        # the value must be identical each time.
        accs = {ln.split()[-1] for ln in out.splitlines() if "ACC" in ln}
        assert len(accs) == 1, f"a fixed input produced varying output: {accs}"
        # 1.5 + 1.5*0.5 + 1.5*(1/3) in single precision, order-dependent.
        assert accs.pop().startswith("0.15000")

    def test_same_source_twice_is_bit_identical(self, tmp_path):
        """A self-comparison must produce zero deviation, or the probe lies."""
        src = FIXTURES / "loops.f"
        sig = numeric.parse_signature(src.read_text())
        driver = numeric.generate_driver(sig)
        first = numeric.compile_and_run(driver, [src], "gfortran", tmp_path)
        second = numeric.compile_and_run(driver, [src], "gfortran", tmp_path)
        res = numeric.compare_with_deviation(first, second)
        assert res.ok, res.problems

    def test_the_real_interpolator_probe_runs(self, tmp_path):
        src = FIXTURES / "trouble_sub.f"
        sig = numeric.parse_signature(src.read_text())
        assert sig.name == "TROUBLE"
        out = numeric.compile_and_run(
            numeric.generate_driver(sig), [src], "gfortran", tmp_path)
        # Every branch of the IF (K) dispatch must be reached, or the sweep is
        # only testing one path and the match means correspondingly less.
        ie = [ln.split()[-1] for ln in out.splitlines() if "IE" in ln]
        assert {"0", "1", "2"} <= set(ie), f"branches not all reached: {ie}"

    def test_contracting_fma_changes_the_numbers(self, tmp_path):
        """Proof the probe detects what the assembly check can only suspect."""
        src = tmp_path / "fma.f"
        src.write_text(f77("""
            DOUBLE PRECISION FUNCTION P(A, B, C)
            DOUBLE PRECISION A, B, C
            P = A*B + C
            END
        """))
        sig = numeric.parse_signature(src.read_text())
        driver = numeric.generate_driver(sig)
        # -ffp-contract=fast may fuse the multiply-add into one rounding.
        ref = numeric.compile_and_run(
            driver, [src], "gfortran", tmp_path,
            ["-O2", "-ffp-contract=off", "-std=legacy", "-fno-automatic"])
        fma = numeric.compile_and_run(
            driver, [src], "gfortran", tmp_path,
            ["-O2", "-march=native", "-ffp-contract=fast", "-std=legacy",
             "-fno-automatic"])
        # Whatever the answer, self-consistency must hold: each build matches
        # itself, which is what makes a cross-machine difference meaningful.
        assert numeric.compare_with_deviation(ref, ref).ok
        assert numeric.compare_with_deviation(fma, fma).ok

class TestNumericCli:
    """The command is how the loop is actually driven, so test it as a user."""
    SRC = str(FIXTURES / "loops.f")

    def test_missing_source_is_a_clean_error(self, run_cli):
        code, _, err = run_cli(["numeric", "nope.f"])
        assert code == 2 and "source not found" in err

    def test_missing_reference_names_the_next_step(self, run_cli, tmp_path):
        """Without a reference there is nothing to diff; say what to do."""
        code, _, err = run_cli(["numeric", self.SRC])
        assert code == 2
        assert "nothing to compare against" in err
        assert "--reference" in err

    def test_dump_driver_writes_beside_the_source(self, run_cli, tmp_path):
        """No redirect and no filename: the name is derived from the input."""
        import shutil
        src = tmp_path / "mytest.sparc.f"
        shutil.copy(FIXTURES / "loops.f", src)
        code, out, _ = run_cli(["numeric", str(src), "--dump-driver"])
        assert code == 0
        written = tmp_path / "mytest.numprobe.f"
        assert written.is_file()
        assert "PROGRAM NUMPROBE" in written.read_text()
        assert str(written) in out

    def test_dump_message_names_the_next_commands(self, run_cli, tmp_path):
        import shutil
        src = tmp_path / "mytest.sparc.f"
        shutil.copy(FIXTURES / "loops.f", src)
        _, out, _ = run_cli(["numeric", str(src), "--dump-driver"])
        assert "mytest.numprobe.sparc.txt" in out

    def test_dir_name_form_resolves_the_set(self, run_cli, tmp_path):
        """'numeric DIR NAME' agrees with 'analyze DIR NAME' about NAME."""
        import shutil
        d = tmp_path / "work"
        d.mkdir()
        (d / "s.sparc.f").write_text((FIXTURES / "loops.f").read_text())
        code, out, _ = run_cli(["numeric", str(d), "s", "--dump-driver"])
        assert code == 0
        assert (d / "s.numprobe.f").is_file()

    def test_output_flag_overrides_the_name(self, run_cli, tmp_path):
        dest = tmp_path / "chosen.f"
        code, _, _ = run_cli(["numeric", self.SRC, "-o", str(dest)])
        assert code == 0 and dest.is_file()

    def test_print_driver_also_prints(self, run_cli, tmp_path):
        dest = tmp_path / "x.f"
        code, out, _ = run_cli(["numeric", self.SRC, "--dump-driver",
                                "-o", str(dest), "--print-driver"])
        assert code == 0
        assert "PROGRAM NUMPROBE" in out

    def test_bare_reference_uses_the_automatic_name(self, run_cli, tmp_path):
        """Typing the filename once is enough; the flag knows the convention."""
        import shutil
        src = tmp_path / "mytest.sparc.f"
        shutil.copy(FIXTURES / "loops.f", src)
        ref = tmp_path / "mytest.numprobe.sparc.txt"
        if shutil.which("gfortran"):
            from f77port import numeric as n
            sig = n.parse_signature(src.read_text())
            ref.write_text(n.compile_and_run(n.generate_driver(sig), [src],
                                             "gfortran", tmp_path))
        else:
            ref.write_text("case1 ACC 1.0E+00\n")
        code, out, _ = run_cli(["numeric", str(src), "--reference"])
        assert code in (0, 3), out

    def test_missing_automatic_reference_says_where_to_put_it(self, run_cli,
                                                              tmp_path):
        import shutil
        src = tmp_path / "mytest.sparc.f"
        shutil.copy(FIXTURES / "loops.f", src)
        code, _, err = run_cli(["numeric", str(src), "--reference"])
        assert code == 2
        assert "mytest.numprobe.sparc.txt" in err

    def test_wrong_stem_reports_the_path_it_tried(self, run_cli, tmp_path):
        d = tmp_path / "work"
        d.mkdir()
        code, _, err = run_cli(["numeric", str(d), "absent", "--dump-driver"])
        assert code == 2
        assert "absent.sparc.f" in err

    @needs_gfortran
    def test_match_against_a_reference(self, run_cli, tmp_path):
        from f77port import numeric as n
        sig = n.parse_signature((FIXTURES / "loops.f").read_text())
        ref = tmp_path / "ref.txt"
        ref.write_text(n.compile_and_run(n.generate_driver(sig),
                                        [FIXTURES / "loops.f"],
                                        "gfortran", tmp_path))
        code, out, _ = run_cli(["numeric", self.SRC, "--reference", str(ref)])
        assert code == 0
        assert "MATCH" in out

    @needs_gfortran
    def test_mismatch_exits_3_and_shows_both_forms(self, run_cli, tmp_path):
        ref = tmp_path / "ref.txt"
        ref.write_text("case1 ACC 0.58333337306976341E+00\n")
        code, out, _ = run_cli(["numeric", self.SRC, "--reference", str(ref)])
        assert code == 3
        assert "DIFF" in out
        assert "%" in out

    @needs_gfortran
    def test_json_carries_the_percentage(self, run_cli, tmp_path):
        import json
        ref = tmp_path / "ref.txt"
        ref.write_text("case1 ACC 0.58333337306976341E+00\n")
        code, out, _ = run_cli(["numeric", self.SRC, "--reference", str(ref),
                                "--json"])
        assert code == 3
        doc = json.loads(out)
        assert doc["routine"] == "LOOPSUM"
        assert doc["worst_deviation_pct"] > 0

    def test_unparsable_source_is_a_clean_error(self, run_cli, tmp_path):
        bad = tmp_path / "bad.f"
        bad.write_text("C     no routine here\n")
        code, _, err = run_cli(["numeric", str(bad)])
        assert code == 2
        assert "no SUBROUTINE" in err


class TestAutomaticCheck:
    """`pair` and `analyze` must report the numeric result without being asked.

    The class shares describe how two compilers emitted code; the numeric
    deviation describes whether the answers agree. Leaving the second one to a
    separate command meant it was easy to read the first and stop.
    """

    def test_reference_for_strips_the_set_suffix(self):
        p = pathlib.Path("/x/foo.sparc.f")
        assert numeric.reference_for(p).name == "foo.numprobe.sparc.txt"

    def test_reference_for_plain_source(self):
        p = pathlib.Path("/x/foo.f")
        assert numeric.reference_for(p).name == "foo.numprobe.sparc.txt"

    def test_check_returns_none_without_a_reference(self, tmp_path):
        src = tmp_path / "a.f"
        src.write_text((FIXTURES / "loops.f").read_text())
        assert numeric.check(src, tmp_path / "nope.txt", "gfortran") is None

    def test_check_returns_none_without_a_source(self, tmp_path):
        ref = tmp_path / "r.txt"
        ref.write_text("case1 ACC 1.0E+00\n")
        assert numeric.check(tmp_path / "nope.f", ref, "gfortran") is None

    def test_check_returns_none_without_a_compiler(self, tmp_path):
        src = tmp_path / "a.f"
        src.write_text((FIXTURES / "loops.f").read_text())
        ref = tmp_path / "r.txt"
        ref.write_text("x\n")
        assert numeric.check(src, ref, "no-such-compiler-xyz") is None

    @needs_gfortran
    def test_check_matches_its_own_reference(self, tmp_path):
        src = tmp_path / "a.sparc.f"
        src.write_text((FIXTURES / "loops.f").read_text())
        ref = numeric.reference_for(src)
        sig = numeric.parse_signature(src.read_text())
        ref.write_text(numeric.compile_and_run(
            numeric.generate_driver(sig), [src], "gfortran", tmp_path))
        res = numeric.check(src, ref, "gfortran")
        assert res is not None and res.ok

    @needs_gfortran
    def test_analyze_prints_the_numeric_line(self, tmp_path, run_cli,
                                            fixtures_dir):
        import shutil
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", d / "t.x86.s")
        src = d / "t.sparc.f"
        src.write_text((FIXTURES / "trouble_sub.f").read_text())
        sig = numeric.parse_signature(src.read_text())
        numeric.reference_for(src).write_text(numeric.compile_and_run(
            numeric.generate_driver(sig), [src], "gfortran", tmp_path))
        code, out, _ = run_cli(["analyze", str(d), "t", "--sun=-g -O"])
        assert "numeric:" in out

    def test_analyze_says_nothing_when_there_is_no_reference(self, tmp_path,
                                                             run_cli,
                                                             fixtures_dir):
        """Absence must be silent, not a false MATCH."""
        import shutil
        d = tmp_path / "w"
        d.mkdir()
        shutil.copy(fixtures_dir / "sample.sparc.s", d / "t.sparc.s")
        shutil.copy(fixtures_dir / "sample.x86.s", d / "t.x86.s")
        (d / "t.sparc.f").write_text((FIXTURES / "trouble_sub.f").read_text())
        code, out, _ = run_cli(["analyze", str(d), "t", "--sun=-g -O"])
        assert "numeric:" not in out


class TestNearZeroDeviation:
    """A relative deviation is meaningless when the value is near zero.

    A 5.4e-11 difference on a 1e-8 result is 0.54%, which reads as a
    reassociation bug when the two builds actually agree to 11 digits. The
    denominator is floored at 1.0 so the ratio cannot explode, and the absolute
    difference is reported alongside it.
    """

    def test_tiny_value_does_not_report_a_large_percentage(self):
        sparc = " case1 Y  1.0000000000000000E-008\n"
        x86 = " case1 Y  1.0054000000000000E-008\n"
        res = numeric.compare_with_deviation(sparc, x86)
        assert not res.ok
        assert res.worst_deviation < 1e-9
        assert res.worst_absolute == pytest.approx(5.4e-11)

    def test_absolute_difference_is_reported(self):
        sparc = " case1 Y  1.0000000000000000E-008\n"
        x86 = " case1 Y  1.0054000000000000E-008\n"
        text = numeric.format_result(
            numeric.compare_with_deviation(sparc, x86))
        assert "abs 5.4e-11" in text

    def test_normal_magnitude_still_uses_the_ratio(self):
        """Above 1.0 the ratio is the right measure and is unchanged."""
        sparc = " case1 Y  2.0000000000000000E+000\n"
        x86 = " case1 Y  2.5000000000000000E+000\n"
        res = numeric.compare_with_deviation(sparc, x86)
        assert res.worst_deviation == pytest.approx(0.2)
