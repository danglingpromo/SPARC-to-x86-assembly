"""Numeric-probe branches that a real routine does not always reach.

Logical arguments, DIMENSION lists, a missing compiler, a probe that exits
non-zero. Each is a path a user can hit with an unusual routine, and each must
produce a clear error rather than a traceback.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import numeric


def write(tmp_path: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = tmp_path / name
    p.write_text(text)
    return p


class TestKinds:
    """A declaration word maps to the kind the probe must declare."""

    CASES = [
        ("logical", "logical"),
        ("complex", "real"),          # unknown kinds fall back to REAL
        ("double precision", "real8"),
        ("real*8", "real8"),
        ("integer", "int"),
        ("real", "real"),
    ]

    @pytest.mark.parametrize("word,kind", CASES, ids=[c[0] for c in CASES])
    def test_a_type_word_maps_to_a_kind(self, word, kind):
        assert numeric._kind_of(word) == kind


class TestDimensionList:
    def test_dimension_statement_with_several_arrays(self):
        """DIMENSION A(N), B(N) must find the second one too."""
        sig = numeric.parse_signature("""\
      SUBROUTINE S(A, B, N)
      REAL A, B
      INTEGER N
      DIMENSION A(N), B(N)
      END
""")
        by_name = {a.name: a for a in sig.args}
        assert by_name["A"].is_array
        assert by_name["B"].is_array

    def test_dimension_statement_with_a_literal_bound(self):
        sig = numeric.parse_signature("""\
      SUBROUTINE S(A, N)
      REAL A
      INTEGER N
      DIMENSION A(1,10)
      END
""")
        a = next(x for x in sig.args if x.name == "A")
        assert a.is_array


class TestDeclarations:
    """A generated variable gets the declaration its kind needs."""

    CASES = [
        ("logical", "L", False, "      LOGICAL L"),
        ("weird", "X", False, "      REAL X"),   # unknown -> REAL
        ("real", "A", True, ""),                 # an array is declared elsewhere
    ]

    @pytest.mark.parametrize("kind,name,is_array,expected", CASES,
                             ids=[f"{c[0]}-{c[1]}" for c in CASES])
    def test_a_declaration_matches_the_kind(self, kind, name, is_array,
                                            expected):
        arg = numeric.Arg(name=name, kind=kind, is_array=is_array)
        assert numeric._declaration(arg) == expected


class TestValueLines:
    """A probe case assigns a value the routine can branch on."""

    def test_logical_value(self):
        arg = numeric.Arg(name="L", kind="logical")
        assert numeric._value_lines(arg, 0) == ["      L = .TRUE."]

    def test_integer_value_cycles_through_signs(self):
        arg = numeric.Arg(name="K", kind="int")
        values = [numeric._value_lines(arg, i)[0] for i in range(5)]
        assert "K = -1" in values[0]
        assert "K = 0" in values[1]
        assert "K = 1" in values[2]

    @pytest.mark.parametrize("kind,suffix", [("real", "E0"), ("real8", "D0")])
    def test_a_real_value_uses_the_right_exponent(self, kind, suffix):
        arg = numeric.Arg(name="X", kind=kind)
        assert suffix in numeric._value_lines(arg, 0)[0]


class TestCompileAndRun:
    def test_missing_compiler_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda _: None)
        with pytest.raises(numeric.NumericError, match="compiler not found"):
            numeric.compile_and_run("      END\n", [], "gfortran", tmp_path)

    def test_compile_failure_raises(self, tmp_path, monkeypatch):
        src = write(tmp_path, "a.f", "      not fortran\n")
        monkeypatch.setattr("shutil.which", lambda _: "/bin/false")
        with pytest.raises(numeric.NumericError, match="building the probe"):
            numeric.compile_and_run("      END\n", [src], "gfortran",
                                    tmp_path)


class TestParseOutput:
    def test_blank_lines_are_skipped(self):
        out = numeric.parse_output("\n\ncase1 Y 1.0E+00\n\n")
        assert out == {"case1 Y": "1.0E+00"}

    def test_a_line_without_a_value_does_not_raise(self):
        """A line with no space is all value and an empty key.

        That is what ``rpartition`` does, and it is not a case the generated
        driver produces. The point of the test is that it does not raise.
        """
        assert numeric.parse_output("lonely\n") == {"": "lonely"}


class TestCompareNumeric:
    def test_missing_from_sparc(self):
        ok, problems = numeric.compare_numeric("", "case1 Y 1.0E+00\n")
        assert not ok
        assert any("missing from the SPARC" in p for p in problems)

    def test_missing_from_x86(self):
        ok, problems = numeric.compare_numeric("case1 Y 1.0E+00\n", "")
        assert not ok
        assert any("missing from the x86" in p for p in problems)

    def test_a_difference_is_reported_with_a_deviation(self):
        ok, problems = numeric.compare_numeric(
            "case1 Y 1.0E+00\n", "case1 Y 1.0000001E+00\n")
        assert not ok
        assert "deviation" in problems[0]

    def test_a_non_numeric_difference_is_reported_plainly(self):
        ok, problems = numeric.compare_numeric(
            "case1 Y abc\n", "case1 Y def\n")
        assert not ok
        assert "sparc=abc" in problems[0]

    def test_identical_output_is_a_match(self):
        ok, problems = numeric.compare_numeric(
            "case1 Y 1.0E+00\n", "case1 Y 1.0E+00\n")
        assert ok
        assert problems == []


class TestRelative:
    def test_zero_and_zero(self):
        assert numeric._relative("0.0", "0.0") == 0.0

    def test_zero_and_nonzero_is_a_full_relative_difference(self):
        assert numeric._relative("0.0", "1.0") == 1.0

    def test_non_numeric(self):
        assert numeric._relative("abc", "1.0") is None


class TestCheck:
    def test_check_returns_none_on_a_numeric_error(self, tmp_path, monkeypatch):
        src = write(tmp_path, "a.f", "      SUBROUTINE S(N)\n"
                                     "      INTEGER N\n      END\n")
        ref = write(tmp_path, "a.numprobe.sparc.txt", "case1 N 1\n")

        def boom(*a, **k):
            raise numeric.NumericError("nope")

        monkeypatch.setattr(numeric, "compile_and_run", boom)
        assert numeric.check(src, ref, "gfortran") is None

    def test_check_returns_none_on_an_os_error(self, tmp_path, monkeypatch):
        src = write(tmp_path, "a.f", "      SUBROUTINE S(N)\n"
                                     "      INTEGER N\n      END\n")
        ref = write(tmp_path, "a.numprobe.sparc.txt", "case1 N 1\n")

        def boom(*a, **k):
            raise OSError("nope")

        monkeypatch.setattr(numeric, "compile_and_run", boom)
        assert numeric.check(src, ref, "gfortran") is None
