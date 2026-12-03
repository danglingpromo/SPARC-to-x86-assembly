"""Tests for the hand-typeable fingerprint code.

The code exists so a result can be carried off an air-gapped machine by typing
it. That makes two properties load-bearing and worth testing directly:

* a valid code round-trips to the same diagnosis, and
* a mistyped code is rejected rather than silently decoding to something else.

The second is the one that matters. A code that decodes to a *different* report
without complaint is worse than no code at all: the reader acts on a diagnosis
that was never measured.
"""

import unittest

from f77port import compare, fingerprint as fp


class _Ratios:
    def __init__(self, sparc, x86, ok=True, worst=0.0, deviations=None,
                 only_in_sparc=(), only_in_x86=()):
        self.sparc = dict(sparc)
        self.x86 = dict(x86)
        self.ok = ok
        self.worst_deviation = worst
        self.deviations = dict(deviations or {})
        self.only_in_sparc = list(only_in_sparc)
        self.only_in_x86 = list(only_in_x86)
        self.unroll_factor = 1.0
        self.sparc_total = sum(sparc.values())
        self.x86_total = sum(x86.values())


class _Leaks:
    def __init__(self, leaks=None):
        self.leaks = dict(leaks or {})

    @property
    def clean(self):
        return not self.leaks


class _Loop:
    def __init__(self, ok=True, worst=0.0):
        self.ok = ok
        self.worst_deviation = worst


class _Rep:
    def __init__(self, ratios, leaks=None, empty=False, empty_side="",
                 build_log="", swapped="", wrong_lang="", binary="", no_fp=False,
                 loop_ratios=None, loop_trusted=False):
        self.ratios = ratios
        self.leaks = _Leaks(leaks)
        self.empty = empty
        self.empty_side = empty_side
        self.build_log = build_log
        self.swapped = swapped
        self.wrong_lang = wrong_lang
        self.binary = binary
        self.no_fp = no_fp
        self.loop_ratios = loop_ratios
        self.loop_trusted = loop_trusted


def _pass_rep():
    return _Rep(
        _Ratios({"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16},
                {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10},
                worst=0.077, deviations={"fcom": 0.077, "fadd": 0.028}),
        loop_ratios=_Loop(True, 0.167), loop_trusted=True)


class TestRoundTrip(unittest.TestCase):
    def test_pass_round_trips(self):
        rep = _pass_rep()
        code = fp.encode(rep)
        d = fp.decode(code)
        self.assertEqual(d["verdict"], "PASS")
        self.assertEqual(d["sparc_total"], 61)
        self.assertEqual(d["x86_total"], 55)
        self.assertAlmostEqual(d["worst_deviation"], 0.077, places=2)
        self.assertEqual(d["worst_class"], "FCOM")
        self.assertAlmostEqual(d["loop_deviation"], 0.167, places=2)

    def test_empty_round_trips(self):
        rep = _Rep(_Ratios({}, {"FADD": 18}), empty=True, empty_side="sparc",
                   build_log="sparc")
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["verdict"], "EMPTY")
        self.assertEqual(d["empty_side"], "sparc")
        self.assertEqual(d["build_log"], "sparc")
        self.assertEqual(d["sparc_total"], 0)

    def test_swapped_round_trips(self):
        rep = _Rep(_Ratios({}, {"FADD": 3}), swapped="sparc-is-x86")
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["swapped"], "sparc-is-x86")

    def test_wrong_lang_and_binary_round_trip(self):
        rep = _Rep(_Ratios({}, {}), wrong_lang="x86", binary="sparc")
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["wrong_lang"], "x86")
        self.assertEqual(d["binary"], "sparc")

    def test_only_in_classes_round_trip(self):
        rep = _Rep(_Ratios({"FADD": 1}, {"FADD": 1},
                           only_in_sparc=["FABS", "FSQRT"],
                           only_in_x86=["FMA"]))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["only_in_sparc"], ["FABS", "FSQRT"])
        self.assertEqual(d["only_in_x86"], ["FMA"])

    def test_present_sparc_round_trips(self):
        """The code must say what the SPARC build actually contains.

        An earlier layout dropped this, claiming it was derivable from
        only_in_sparc. It is not: only_in_sparc is sa_keys - sb_keys, and the
        full sa_keys cannot be rebuilt from that plus two totals.
        """
        rep = _Rep(_Ratios({"FADD": 18, "FMUL": 14, "FCOM": 16},
                           {"FADD": 18}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["present_sparc"], ["FADD", "FCOM", "FMUL"])

    def test_present_sparc_accepts_lowercase_keys(self):
        """RatioComparison.sparc is keyed by the lowercase enum value."""
        rep = _Rep(_Ratios({"fadd": 3, "fcom": 2}, {"fadd": 3}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["present_sparc"], ["FADD", "FCOM"])

    def test_unroll_is_derived_not_stored(self):
        """unroll_factor is sparc_total/x86_total, so it needs no bits."""
        rep = _Rep(_Ratios({"FADD": 10}, {"FADD": 5}))
        d = fp.decode(fp.encode(rep))
        self.assertAlmostEqual(d["unroll_factor"], 2.0, places=2)

    def test_no_worst_class_is_empty_string(self):
        rep = _Rep(_Ratios({"FADD": 1}, {"FADD": 1}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["worst_class"], "")

    def test_no_loop_is_none(self):
        rep = _Rep(_Ratios({"FADD": 1}, {"FADD": 1}))
        d = fp.decode(fp.encode(rep))
        self.assertIsNone(d["loop_ratio_ok"])


class TestLength(unittest.TestCase):
    def test_code_is_short_enough_to_type(self):
        code = fp.encode(_pass_rep())
        self.assertLessEqual(len(code), 48, code)

    def test_code_shape(self):
        code = fp.encode(_pass_rep())
        # 37 payload chars in 10 quads -> 9 dashes; last quad is 1 char.
        self.assertEqual(code.count("-"), 9, code)
        groups = code.split("-")
        for group in groups[:-1]:
            self.assertEqual(len(group), 4, code)
        self.assertEqual(len(groups[-1]), 1, code)

    def test_payload_matches_declared_bits(self):
        self.assertEqual(fp._NBYTES, 23)
        self.assertEqual(fp._NCHARS, 37)
        self.assertEqual(fp._NBYTES * 8 + fp._PAD, fp._NCHARS * 5)

    def test_per_class_counts_round_trip(self):
        """The four counted classes survive exactly.

        This is what turns 'fadd share differs by 0.294' into 'sparc fadd=0,
        x86 fadd=18' -- a fact checkable against the listing rather than a
        share that has to be trusted.
        """
        rep = _Rep(_Ratios({"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16},
                           {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["sparc_counts"],
                         {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 16})
        self.assertEqual(d["x86_counts"],
                         {"FADD": 18, "FMUL": 14, "FSUB": 13, "FCOM": 10})

    def test_counts_cap_at_255(self):
        rep = _Rep(_Ratios({"FADD": 400}, {"FADD": 400}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["sparc_counts"]["FADD"], 255)

    def test_absent_class_counts_as_zero(self):
        rep = _Rep(_Ratios({"FADD": 2}, {"FADD": 2}))
        d = fp.decode(fp.encode(rep))
        self.assertEqual(d["sparc_counts"]["FCOM"], 0)
        self.assertEqual(d["x86_counts"]["FCOM"], 0)


class TestTypingTolerance(unittest.TestCase):
    def test_lowercase_accepted(self):
        code = fp.encode(_pass_rep())
        self.assertEqual(fp.decode(code.lower()), fp.decode(code))

    def test_dashes_optional(self):
        code = fp.encode(_pass_rep())
        self.assertEqual(fp.decode(code.replace("-", "")), fp.decode(code))

    def test_spaces_accepted(self):
        code = fp.encode(_pass_rep())
        self.assertEqual(fp.decode(code.replace("-", " ")), fp.decode(code))

    def test_confusables_folded(self):
        """I/L/O/U cannot appear in a valid code, so they fold to 1/1/0/V."""
        code = fp.encode(_pass_rep())
        # Substitute a confusable for a character it is confused with.
        for wrong, right in (("O", "0"), ("I", "1"), ("L", "1"), ("U", "V")):
            if right in code:
                mangled = code.replace(right, wrong, 1)
                self.assertEqual(fp.decode(mangled), fp.decode(code),
                                 f"{wrong} did not fold to {right}")


class TestTypoRejection(unittest.TestCase):
    """A mistyped code must be rejected, never silently decoded."""

    def test_wrong_length_rejected(self):
        code = fp.encode(_pass_rep())
        with self.assertRaises(ValueError):
            fp.decode(code[:-1])
        with self.assertRaises(ValueError):
            fp.decode(code + "0")

    def test_invalid_character_rejected(self):
        code = fp.encode(_pass_rep())
        # '!' is not in the alphabet and does not fold.
        with self.assertRaises(ValueError):
            fp.decode("!" + code[1:])

    def test_last_character_typo_rejected(self):
        """The padding bits must catch a typo in the final character.

        14 bytes is 112 bits; 23 characters is 115 bits, so the last character
        carries two real bits and three padding bits. Without the padding check
        87.5% of wrong values in that position decode to the same payload, and
        the checksum cannot see them because it is computed over the bytes.
        """
        code = fp.encode(_pass_rep())
        last = code[-1]
        for cand in fp._ALPHABET:
            if cand == last:
                continue
            mangled = code[:-1] + cand
            try:
                d = fp.decode(mangled)
            except ValueError:
                continue
            # If it decoded, it must be the same report -- never a different one.
            self.assertEqual(d, fp.decode(code),
                             f"typo {last}->{cand} decoded to a different "
                             f"report")

    def test_single_character_typo_never_changes_the_report(self):
        """Exhaustive: every single-character substitution either raises or
        decodes to the identical report. A silent change is the failure mode
        this whole encoding exists to avoid."""
        code = fp.encode(_pass_rep())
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
                self.assertEqual(d, good,
                                 f"typo at position {i} ({flat[i]}->{cand}) "
                                 f"decoded to a different report")

    def test_checksum_catches_a_middle_typo(self):
        """A typo in the payload must be caught by the checksum."""
        code = fp.encode(_pass_rep())
        flat = code.replace("-", "")
        caught = 0
        for i in range(len(flat) - 1):
            for cand in fp._ALPHABET:
                if cand == flat[i]:
                    continue
                mangled = flat[:i] + cand + flat[i + 1:]
                try:
                    fp.decode(mangled)
                except ValueError:
                    caught += 1
        self.assertGreater(caught, 0, "no typo was ever caught")


class TestRealReports(unittest.TestCase):
    """Round-trip against reports built from the real fixture listings."""

    def test_fixture_pass_report_round_trips(self):
        import pathlib
        fix = pathlib.Path(__file__).parent / "fixtures"
        sparc = (fix / "sample.sparc.s").read_text()
        x86 = (fix / "sample.x86.s").read_text()
        rep = compare.build_report(sparc, x86)
        code = fp.encode(rep)
        d = fp.decode(code)
        self.assertEqual(d["verdict"], "PASS")
        self.assertEqual(d["sparc_total"], rep.ratios.sparc_total)
        self.assertEqual(d["x86_total"], rep.ratios.x86_total)

    def test_fixture_leaky_report_round_trips(self):
        import pathlib
        fix = pathlib.Path(__file__).parent / "fixtures"
        sparc = (fix / "sample.sparc.s").read_text()
        x86 = (fix / "leaky.x86.s").read_text()
        rep = compare.build_report(sparc, x86)
        code = fp.encode(rep)
        d = fp.decode(code)
        self.assertEqual(d["verdict"], "FAIL")
        self.assertFalse(d["leaks_clean"])


class TestFirstToken(unittest.TestCase):
    """The code must say what the unparseable file actually starts with.

    A build log and a Fortran source both produce a FAIL with sp=0, and the
    flag bits alone cannot separate them. The first token does: 'compiling'
    means the wrapper captured its own command line, 'subroutine' means the
    wrong file was supplied, '.file' means the listing is real and the failure
    is elsewhere.
    """

    def _with_token(self, tok):
        rep = _Rep(_Ratios({}, {"FADD": 1}), empty=True, empty_side="sparc")
        rep.first_token = tok
        return fp.decode(fp.encode(rep))

    def test_build_command_recognised(self):
        self.assertEqual(self._with_token("compiling")["first_token"],
                         "build-cmd")
        self.assertEqual(self._with_token("f77")["first_token"], "build-cmd")
        self.assertEqual(self._with_token("sparc_compiler_rc=0")["first_token"],
                         "build-cmd")

    def test_fortran_source_recognised(self):
        self.assertEqual(self._with_token("subroutine")["first_token"],
                         "fortran")
        self.assertEqual(self._with_token("PROGRAM")["first_token"], "fortran")

    def test_assembly_recognised(self):
        self.assertEqual(self._with_token(".file")["first_token"], "asm")
        self.assertEqual(self._with_token(".section")["first_token"], "asm")

    def test_binary_recognised(self):
        self.assertEqual(self._with_token("\x7fELF")["first_token"], "binary")

    def test_unknown_token_is_empty_not_wrong(self):
        self.assertEqual(self._with_token("zebra")["first_token"], "")

    def test_describe_reports_the_token(self):
        rep = _Rep(_Ratios({}, {"FADD": 1}), empty=True, empty_side="sparc",
                   build_log="sparc")
        rep.first_token = "compiling"
        self.assertIn("first=build-cmd", fp.describe(fp.encode(rep)))


class TestDescribe(unittest.TestCase):
    def test_describe_names_the_worst_class(self):
        text = fp.describe(fp.encode(_pass_rep()))
        self.assertIn("verdict=PASS", text)
        # 0.077 quantises to 20/255 = 0.0784, so the code says 0.078.
        self.assertIn("dev=0.078(fcom)", text)

    def test_describe_names_the_empty_side(self):
        rep = _Rep(_Ratios({}, {"FADD": 1}), empty=True, empty_side="sparc",
                   build_log="sparc")
        text = fp.describe(fp.encode(rep))
        self.assertIn("empty=sparc", text)
        self.assertIn("build-log=sparc", text)


if __name__ == "__main__":
    unittest.main()
