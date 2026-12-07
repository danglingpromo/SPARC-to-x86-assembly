"""The hand-typeable fingerprint code.

The code exists so a result can be carried off an air-gapped machine by typing
it, which makes two properties load-bearing:

* a valid code round-trips to the same diagnosis, and
* a mistyped code is rejected rather than silently decoding to something else.

The second matters more. A code that decodes to a *different* report without
complaint is worse than no code at all: the reader acts on a diagnosis that was
never measured.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from f77port import compare
from f77port import fingerprint as fp


# --------------------------------------------------------------------------
# Report stand-ins
#
# These were four hand-written classes with __init__ bodies. SimpleNamespace
# carries the same attribute surface with none of the boilerplate, and the one
# constructor below documents the whole shape in one place.
# --------------------------------------------------------------------------

def make_report(sparc=None, x86=None, *, ok=True, worst=0.0, deviations=None,
                only_in_sparc=(), only_in_x86=(), leaks=None, empty=False,
                empty_side="", build_log="", swapped="", wrong_lang="",
                binary="", no_fp=False, loop=None, loop_trusted=False,
                first_token="-"):
    sparc = sparc or {}
    x86 = x86 or {}
    ratios = SimpleNamespace(
        sparc=dict(sparc), x86=dict(x86), ok=ok, worst_deviation=worst,
        deviations=dict(deviations or {}),
        only_in_sparc=list(only_in_sparc), only_in_x86=list(only_in_x86),
        sparc_total=sum(sparc.values()), x86_total=sum(x86.values()),
    )
    ns = SimpleNamespace(
        ratios=ratios,
        leaks=SimpleNamespace(leaks=dict(leaks or {}),
                              clean=not leaks),
        empty=empty, empty_side=empty_side, build_log=build_log,
        swapped=swapped, wrong_lang=wrong_lang, binary=binary, no_fp=no_fp,
        loop_ratios=loop, loop_trusted=loop_trusted, first_token=first_token,
    )
    # Bind the *real* properties rather than restating their formulas. A
    # stand-in that re-derives "ok" would keep passing after the definition
    # changed, which is the drift those properties exist to prevent.
    ns.loop_verdict_fails = compare.Report.loop_verdict_fails.fget(ns)
    ns.ok = compare.Report.ok.fget(ns)
    return ns


@pytest.fixture
def passing():
    """A PASS report with all four counted classes present on both sides."""
    return make_report(
        {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16},
        {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10},
        worst=0.077, deviations={"fcom": 0.077, "fadd": 0.028},
        loop=SimpleNamespace(ok=True, worst_deviation=0.167),
        loop_trusted=True)


def roundtrip(rep):
    return fp.decode(fp.encode(rep))


# --------------------------------------------------------------------------
# Round-trip
# --------------------------------------------------------------------------

class TestRoundTrip:
    def test_pass_round_trips(self, passing):
        d = roundtrip(passing)
        assert d["verdict"] == "PASS"
        assert (d["sparc_total"], d["x86_total"]) == (61, 55)
        assert d["worst_deviation"] == pytest.approx(0.077, abs=0.002)
        assert d["worst_class"] == "FCOM"
        assert d["loop_deviation"] == pytest.approx(0.167, abs=0.002)

    def test_empty_round_trips(self):
        d = roundtrip(make_report(x86={"FADD": 18}, empty=True,
                                  empty_side="sparc", build_log="sparc"))
        assert (d["verdict"], d["empty_side"], d["build_log"]) == \
            ("EMPTY", "sparc", "sparc")
        assert d["sparc_total"] == 0

    @pytest.mark.parametrize("field,value", [
        ("swapped", "sparc-is-x86"),
        ("wrong_lang", "x86"),
        ("binary", "sparc"),
    ])
    def test_diagnostic_fields_round_trip(self, field, value):
        assert roundtrip(make_report(**{field: value}))[field] == value

    def test_only_in_classes_round_trip(self):
        d = roundtrip(make_report({"FADD": 1}, {"FADD": 1},
                                  only_in_sparc=["FABS", "FSQRT"],
                                  only_in_x86=["FMA"]))
        assert d["only_in_sparc"] == ["FABS", "FSQRT"]
        assert d["only_in_x86"] == ["FMA"]

    def test_present_sparc_round_trips(self):
        """The code must say what the SPARC build actually contains.

        An earlier layout dropped this, claiming it was derivable from
        only_in_sparc. It is not: only_in_sparc is ``sa_keys - sb_keys``, and
        the full ``sa_keys`` cannot be rebuilt from that plus two totals.
        """
        d = roundtrip(make_report({"FADD": 18, "FMUL": 14, "FCOM": 16},
                                  {"FADD": 18}))
        assert d["present_sparc"] == ["FADD", "FCOM", "FMUL"]

    def test_present_sparc_accepts_lowercase_keys(self):
        """RatioComparison.sparc is keyed by the lowercase enum value."""
        d = roundtrip(make_report({"fadd": 3, "fcom": 2}, {"fadd": 3}))
        assert d["present_sparc"] == ["FADD", "FCOM"]

    def test_unroll_is_derived_not_stored(self):
        """unroll_factor is sparc_total/x86_total, so it needs no bits."""
        d = roundtrip(make_report({"FADD": 10}, {"FADD": 5}))
        assert d["unroll_factor"] == pytest.approx(2.0)

    def test_absent_values_are_empty(self):
        d = roundtrip(make_report({"FADD": 1}, {"FADD": 1}))
        assert d["worst_class"] == ""
        assert d["loop_ratio_ok"] is None


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------

class TestLayout:
    def test_code_is_short_enough_to_type(self, passing):
        # 40 payload chars plus nine dashes. The ceiling exists because the
        # whole feedback loop is retyping this line by hand.
        assert len(fp.encode(passing)) <= 52

    def test_code_shape(self, passing):
        code = fp.encode(passing)
        groups = code.split("-")
        # 40 payload chars is ten whole quads -- no ragged tail.
        assert len(groups) == 10, code
        assert [len(g) for g in groups] == [4] * 10, code

    def test_payload_bits_add_up(self):
        assert fp._NBYTES * 8 + fp._PAD == fp._NCHARS * 5
        assert fp._NBYTES == 25
        assert fp._NCHARS == 40
        assert fp._PAD == 0


class TestCounts:
    def test_per_class_counts_round_trip(self):
        """Turns 'fadd share differs by 0.294' into 'fadd 0/18' — checkable."""
        rep = make_report({"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16},
                          {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10})
        d = roundtrip(rep)
        assert d["sparc_counts"] == \
            {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16}
        assert d["x86_counts"] == \
            {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10}

    def test_counts_cap_at_255(self):
        d = roundtrip(make_report({"FADD": 400}, {"FADD": 400}))
        assert d["sparc_counts"]["FADD"] == 255

    def test_absent_class_counts_as_zero(self):
        d = roundtrip(make_report({"FADD": 2}, {"FADD": 2}))
        assert d["sparc_counts"]["FCOM"] == 0
        assert d["x86_counts"]["FCOM"] == 0


# --------------------------------------------------------------------------
# Typing tolerance
# --------------------------------------------------------------------------

class TestTypingTolerance:
    @pytest.mark.parametrize("mangle", [
        str.lower,
        lambda c: c.replace("-", ""),
        lambda c: c.replace("-", " "),
    ], ids=["lowercase", "no-dashes", "spaces"])
    def test_forgiving_input(self, passing, mangle):
        code = fp.encode(passing)
        assert fp.decode(mangle(code)) == fp.decode(code)

    @pytest.mark.parametrize("wrong,right", [("O", "0"), ("I", "1"),
                                             ("L", "1"), ("U", "V")])
    def test_confusables_folded(self, wrong, right):
        """I/L/O/U cannot appear in a valid code, so they fold on input.

        The payload is searched across several reports rather than one, because
        a single code need not contain every foldable character -- the 'V' case
        was silently untested when only one fixture was used.
        """
        candidates = [
            fp.encode(make_report({"FADD": n}, {"FADD": n}))
            for n in range(1, 40)
        ]
        code = next((c for c in candidates if right in c), None)
        assert code is not None, f"no sample code contains {right}"
        assert fp.decode(code.replace(right, wrong, 1)) == fp.decode(code)


# --------------------------------------------------------------------------
# Typo rejection — the property the encoding exists for
# --------------------------------------------------------------------------

class TestTypos:
    def test_wrong_length_rejected(self, passing):
        code = fp.encode(passing)
        for bad in (code[:-1], code + "0"):
            with pytest.raises(ValueError):
                fp.decode(bad)

    def test_invalid_character_rejected(self, passing):
        code = fp.encode(passing)
        with pytest.raises(ValueError):
            fp.decode("!" + code[1:])

    def test_single_character_typo_never_changes_the_report(self, passing):
        """Exhaustive: every substitution either raises or decodes identically.

        A silent change is the failure mode this whole encoding exists to
        avoid, so the assertion is on the *decoded report*, not merely on
        whether an exception was raised.
        """
        code = fp.encode(passing)
        good = fp.decode(code)
        flat = code.replace("-", "")
        for i in range(len(flat)):
            for cand in fp._ALPHABET:
                if cand == flat[i]:
                    continue
                mangled = flat[:i] + cand + flat[i + 1:]
                try:
                    d = fp.decode(mangled)
                except ValueError:
                    continue
                assert d == good, (
                    f"typo at position {i} ({flat[i]}->{cand}) decoded to a "
                    f"different report")

    def test_checksum_catches_typos(self, passing):
        code = fp.encode(passing)
        flat = code.replace("-", "")
        caught = 0
        for i in range(len(flat) - 1):
            for cand in fp._ALPHABET:
                if cand == flat[i]:
                    continue
                try:
                    fp.decode(flat[:i] + cand + flat[i + 1:])
                except ValueError:
                    caught += 1
        assert caught > 0


# --------------------------------------------------------------------------
# Real reports
# --------------------------------------------------------------------------

class TestRealReports:
    def test_fixture_pass_report_round_trips(self, fixtures_dir):
        rep = compare.build_report(
            (fixtures_dir / "sample.sparc.s").read_text(),
            (fixtures_dir / "sample.x86.s").read_text())
        d = roundtrip(rep)
        assert d["verdict"] == "PASS"
        assert d["sparc_total"] == rep.ratios.sparc_total
        assert d["x86_total"] == rep.ratios.x86_total

    def test_fixture_leaky_report_round_trips(self, fixtures_dir):
        rep = compare.build_report(
            (fixtures_dir / "sample.sparc.s").read_text(),
            (fixtures_dir / "leaky.x86.s").read_text())
        d = roundtrip(rep)
        assert d["verdict"] == "FAIL"
        assert not d["leaks_clean"]


# --------------------------------------------------------------------------
# First token
# --------------------------------------------------------------------------

class TestFirstToken:
    """A build log and a Fortran source both give FAIL with sp=0.

    The flag bits cannot separate them; the first token can. 'compiling' means
    the wrapper captured its own command line, 'subroutine' means the wrong
    file was supplied, '.file' means the listing is real and the failure is
    elsewhere.
    """

    @pytest.mark.parametrize("token,bucket", [
        ("compiling", "build-cmd"),
        ("f77", "build-cmd"),
        ("sparc_compiler_rc=0", "build-cmd"),
        ("subroutine", "fortran"),
        ("PROGRAM", "fortran"),
        (".file", "asm"),
        (".section", "asm"),
        ("\x7fELF", "binary"),
        ("zebra", ""),
    ])
    def test_token_buckets(self, token, bucket):
        rep = make_report(x86={"FADD": 1}, empty=True, empty_side="sparc",
                          first_token=token)
        assert roundtrip(rep)["first_token"] == bucket

    def test_describe_reports_the_token(self):
        rep = make_report(x86={"FADD": 1}, empty=True, empty_side="sparc",
                          build_log="sparc", first_token="compiling")
        assert "first=build-cmd" in fp.describe(fp.encode(rep))


# --------------------------------------------------------------------------
# describe() wording
# --------------------------------------------------------------------------

class TestDescribe:
    def test_names_the_worst_class(self, passing):
        text = fp.describe(fp.encode(passing))
        assert "verdict=PASS" in text
        # 0.077 quantises to 20/255 = 0.0784, so the code says 0.078.
        assert "dev=0.078(fcom)" in text

    def test_names_the_empty_side(self):
        rep = make_report(x86={"FADD": 1}, empty=True, empty_side="sparc",
                          build_log="sparc")
        text = fp.describe(fp.encode(rep))
        assert "empty=sparc" in text
        assert "build-log=sparc" in text

# --------------------------------------------------------------------------
# The guards and the describe() fields that only a specific report reaches
# --------------------------------------------------------------------------

class TestPaddingGuard:
    """A code whose last character is wrong decodes to a different report.

    The padding bits are the only thing that catches it, so the guard is
    asserted rather than assumed.
    """

    def test_a_code_with_a_wrong_last_character_is_rejected(self):
        good = fp.encode(make_report(x86={"FADD": 1}))
        alphabet = fp._ALPHABET
        last = good[-1]
        wrong = alphabet[(alphabet.index(last) + 1) % len(alphabet)]
        bad = good[:-1] + wrong
        with pytest.raises(ValueError):
            fp.decode(bad)

    def test_a_code_with_no_padding_is_accepted(self):
        # _PAD is a module constant; when it is zero the guard is a no-op.
        assert fp.decode(fp.encode(make_report(x86={"FADD": 1})))


class TestCap:
    @pytest.mark.parametrize("value,expected", [
        (0, 0), (5, 5), (255, 255), (300, 255), (-4, 0),
    ])
    def test_a_number_is_clamped(self, value, expected):
        assert fp.FingerprintCodec.cap(value) == expected

    @pytest.mark.parametrize("value", [None, "x", object()])
    def test_a_non_number_is_zero(self, value):
        assert fp.FingerprintCodec.cap(value) == 0


class TestVerdictOf:
    def test_no_report_is_unknown(self):
        assert fp.FingerprintCodec.verdict_of(None) == "unknown"

    def test_an_empty_report_is_empty(self):
        rep = make_report(x86={"FADD": 1}, empty=True, empty_side="sparc")
        assert fp.FingerprintCodec.verdict_of(rep) == "EMPTY"

    def test_a_passing_report_is_pass(self, passing):
        assert fp.FingerprintCodec.verdict_of(passing) == "PASS"


class TestWorstClass:
    def test_no_report_is_no_class(self):
        assert fp.FingerprintCodec.worst_class(None) == fp._NO_CLASS

    def test_no_deviations_is_no_class(self):
        rep = make_report(x86={"FADD": 1})
        assert fp.FingerprintCodec.worst_class(rep) == fp._NO_CLASS

    def test_an_unknown_class_name_is_no_class(self):
        rep = make_report(x86={"FADD": 1}, deviations={"zebra": 0.5})
        assert fp.FingerprintCodec.worst_class(rep) == fp._NO_CLASS

    def test_the_largest_deviation_wins(self):
        rep = make_report(x86={"FADD": 1},
                          deviations={"fadd": 0.1, "fcom": 0.9})
        assert fp.FingerprintCodec.worst_class(rep) == \
            fp.CLASS_ORDER.index("FCOM")


class TestDescribeFields:
    """Every optional field must be printable, or a diagnosis is lost."""

    def test_swapped_is_named(self):
        rep = make_report(x86={"FADD": 1}, swapped="sparc-is-x86")
        assert "swapped=" in fp.describe(fp.encode(rep))

    def test_wrong_language_is_named(self):
        rep = make_report(x86={"FADD": 1}, wrong_lang="sparc")
        assert "not-asm=" in fp.describe(fp.encode(rep))

    def test_binary_is_named(self):
        rep = make_report(x86={"FADD": 1}, binary="x86")
        assert "not-text=" in fp.describe(fp.encode(rep))

    def test_no_fp_is_named(self):
        rep = make_report(x86={"FADD": 1}, no_fp=True)
        assert "nofp=1" in fp.describe(fp.encode(rep))

    def test_candidates_are_named(self):
        rep = make_report(x86={"FADD": 1})
        assert "nearby=" in fp.describe(fp.encode(rep, cands=3))

    def test_no_compiler_is_named(self):
        rep = make_report(x86={"FADD": 1})
        assert "no-compiler=1" in fp.describe(fp.encode(rep, no_compiler=True))

    def test_only_in_sparc_is_named(self):
        rep = make_report({"FADD": 1}, {"FADD": 1}, only_in_sparc=["fcom"])
        assert "only-sparc=FCOM" in fp.describe(fp.encode(rep))

    def test_only_in_x86_is_named(self):
        rep = make_report({"FADD": 1}, {"FADD": 1}, only_in_x86=["fcom"])
        assert "only-x86=FCOM" in fp.describe(fp.encode(rep))


class TestFirstTokenFallbacks:
    """A wrapper script names its status field however it likes.

    The table cannot list every spelling, so a leading ``<word>_rc=`` is
    treated as a build command and a token that merely *starts* with a known
    word is bucketed by that word.
    """

    @pytest.mark.parametrize("token,bucket", [
        ("compiling-foo", "build-cmd"),
        ("subroutine_x", "fortran"),
        (".file2", "asm"),
        ("sparc_compiler_rc=0", "build-cmd"),
        ("x86_rc=0", "build-cmd"),
        ("rc=0", "build-cmd"),
        ("status=1", "build-cmd"),
        ("result=0", "build-cmd"),
        ("zebra", ""),
    ])
    def test_the_fallback_buckets(self, token, bucket):
        rep = make_report(x86={"FADD": 1}, empty=True, empty_side="sparc",
                          first_token=token)
        assert roundtrip(rep)["first_token"] == bucket
