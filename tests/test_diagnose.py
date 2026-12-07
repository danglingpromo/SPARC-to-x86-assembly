"""The diagnosis: what looks wrong, and which files to open.

A fingerprint says "different" and nothing more. These tests pin the rules that
turn the scan's own evidence into a ranked list, because a diagnostic that
cries wolf sends the reader to the wrong file with confidence.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, diagnose, shortcode


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def kinds(graph) -> set[str]:
    return {f.kind for f in diagnose.findings(graph)}


class TestShortCode:
    def test_a_code_is_sixteen_characters_in_four_groups(self):
        c = shortcode.code("anything")
        assert len(c) == 19 and c.count("-") == 3

    def test_a_code_has_no_confusable_characters(self):
        for seed in range(50):
            c = shortcode.code(str(seed))
            assert not set(c) & set("ILOU"), c

    def test_the_same_input_gives_the_same_code(self):
        assert shortcode.code("x") == shortcode.code("x")

    def test_a_different_input_gives_a_different_code(self):
        assert shortcode.code("x") != shortcode.code("y")

    @pytest.mark.parametrize("typed", [
        "ABCD-EFGH-JKMN-PQRS",
        "abcd-efgh-jkmn-pqrs",
        "ABCDEFGHJKMNPQRS",
        "ABCD EFGH JKMN PQRS",
    ])
    def test_normalise_ignores_case_dashes_and_spaces(self, typed):
        assert shortcode.normalise(typed) == "ABCD-EFGH-JKMN-PQRS"

    @pytest.mark.parametrize("typed,expected", [
        ("O", "0"), ("I", "1"), ("L", "1"), ("U", "V"),
    ])
    def test_normalise_folds_the_confusable_characters(self, typed, expected):
        assert shortcode.normalise(typed) == expected

    def test_is_well_formed_accepts_a_real_code(self):
        assert shortcode.is_well_formed(shortcode.code("x"))

    def test_is_well_formed_rejects_a_short_code(self):
        assert not shortcode.is_well_formed("ABC")


class TestCleanTree:
    def test_a_healthy_tree_has_no_findings(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert diagnose.findings(g) == []

    def test_a_clean_tree_still_has_a_code(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert shortcode.is_well_formed(diagnose.code(g))


class TestMissingSubmake:
    def test_a_submake_pointing_nowhere_is_high_severity(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C nosuchdir\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g) if f.kind == "submake-missing"]
        assert found and found[0].severity == "high"

    def test_the_missing_directory_is_named(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C nosuchdir\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        text = " ".join(e for f in diagnose.findings(g) for e in f.evidence)
        assert "nosuchdir" in text


class TestMissingSource:
    def test_a_listed_source_that_does_not_exist_is_high(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = a.f b.f c.f\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g) if f.kind == "source-missing"]
        assert found and found[0].severity == "high"

    def test_the_missing_name_is_named(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = a.f b.f c.f\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        text = " ".join(e for f in diagnose.findings(g) for e in f.evidence)
        assert "b.f" in text


class TestMissingInclude:
    def test_an_unresolved_include_is_high(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      INCLUDE 'nope.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g) if f.kind == "include-missing"]
        assert found and found[0].severity == "high"

    def test_the_including_file_is_named(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      INCLUDE 'nope.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        text = " ".join(e for f in diagnose.findings(g) for e in f.evidence)
        assert "a.f" in text


class TestUnresolvedCalls:
    def test_a_call_to_nothing_is_reported(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      CALL NOWHERE(1)\n      END\n")
        g = callgraph.build([tmp_path])
        assert "unresolved-calls" in kinds(g)

    def test_the_most_called_name_comes_first(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        for i in range(3):
            write(tmp_path, f"a{i}.f",
                  f"      SUBROUTINE A{i}\n      CALL POPULAR(1)\n"
                  f"      CALL RARE(1)\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g)
                 if f.kind == "unresolved-calls"][0]
        assert "POPULAR" in found.evidence[0]

    def test_the_callers_are_named(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      CALL NOWHERE(1)\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g)
                 if f.kind == "unresolved-calls"][0]
        assert "A" in " ".join(found.evidence)


class TestDuplicateDefinitions:
    def test_one_name_in_two_files_is_reported(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE SAME\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE SAME\n      END\n")
        g = callgraph.build([tmp_path])
        assert "duplicate-definitions" in kinds(g)

    def test_it_is_low_severity(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE SAME\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE SAME\n      END\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g)
                 if f.kind == "duplicate-definitions"][0]
        assert found.severity == "low"


class TestOrdering:
    def test_high_severity_comes_first(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = a.f b.f c.f\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE SAME\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE SAME\n      END\n")
        g = callgraph.build([tmp_path])
        severities = [f.severity for f in diagnose.findings(g)]
        assert severities == sorted(severities,
                                    key=lambda s: {"high": 0, "medium": 1,
                                                   "low": 2}[s])


class TestCode:
    def test_the_code_covers_the_diagnosis_not_the_graph(self, tmp_path):
        """Two trees with the same problem print the same code, even when
        their routine counts differ."""
        for name, count in (("one", 1), ("two", 3)):
            d = tmp_path / name
            d.mkdir()
            write(d, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
            for i in range(count):
                write(d, f"a{i}.f",
                      f"      SUBROUTINE A{i}\n      INCLUDE 'nope.inc'\n"
                      f"      END\n")
        first = callgraph.build([tmp_path / "one"])
        second = callgraph.build([tmp_path / "two"])
        assert diagnose.code(first) == diagnose.code(second)

    def test_a_clean_tree_and_a_broken_one_differ(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        clean = callgraph.build([tmp_path])
        write(tmp_path, "b.f",
              "      SUBROUTINE B\n      INCLUDE 'nope.inc'\n      END\n")
        broken = callgraph.build([tmp_path])
        assert diagnose.code(clean) != diagnose.code(broken)


class TestReport:
    def test_the_report_carries_the_code_and_the_findings(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f",
              "      SUBROUTINE A\n      INCLUDE 'nope.inc'\n      END\n")
        g = callgraph.build([tmp_path])
        rep = diagnose.report(g)
        assert shortcode.is_well_formed(rep["code"])
        assert rep["findings"] and not rep["clean"]

    def test_a_clean_tree_reports_clean(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert diagnose.report(g)["clean"] is True


class TestNoteBuckets:
    """Every note the scan can write must land in a bucket.

    An unrecognised note is still reported: dropping one would hide the very
    thing it was written to say.
    """

    @pytest.mark.parametrize("note,kind", [
        ("Makefile: sub-make directory not found: lib", "submake-missing"),
        ("Makefile: sub-make has no makefile: /x", "submake-missing"),
        ("Makefile: source not found: a.f", "source-missing"),
        ("Makefile: include not found: x.mk", "include-missing"),
        ("unresolved include 'nope.inc' (first seen in a.f)", "include-missing"),
        ("cannot read /x/a.f: denied", "unreadable"),
        ("Makefile: include cycle at a.mk; stopped", "include-cycle"),
        ("Makefile: include nesting too deep; stopped", "include-cycle"),
        ("Makefile: unresolved $(shell ls)", "makefile-computed"),
        ("Makefile: something else entirely", "other"),
    ])
    def test_a_note_lands_in_the_right_bucket(self, note, kind):
        assert diagnose._note_kind(note) == kind

    def test_an_unrecognised_note_is_still_reported(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        g.notes.append("Makefile: something else entirely")
        found = [f for f in diagnose.findings(g) if f.kind == "other"]
        assert found and found[0].severity == "low"


class TestFilesInNotes:
    def test_a_path_in_a_note_yields_its_file_name(self):
        assert diagnose._files_in(["cannot read /x/y/a.f: denied"]) == ["a.f"]

    def test_a_bare_name_without_a_slash_is_ignored(self):
        assert diagnose._files_in(["source not found: a.f"]) == []

    def test_duplicate_names_are_listed_once(self):
        notes = ["cannot read /x/a.f: no", "cannot read /y/a.f: no"]
        assert diagnose._files_in(notes) == ["a.f"]

    def test_the_list_is_capped(self):
        notes = [f"cannot read /x/f{i}.f: no" for i in range(20)]
        assert len(diagnose._files_in(notes)) == diagnose.EXAMPLES


class TestRepoEmpty:
    def test_a_repo_that_claimed_sources_but_yielded_none_is_high(self,
                                                                 tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        # Simulate the signature: the Makefile claimed sources, nothing came.
        g.repos[0]["sources"] = 5
        g.nodes.clear()
        found = [f for f in diagnose.findings(g) if f.kind == "repo-empty"]
        assert found and found[0].severity == "high"

    def test_a_repo_claiming_few_sources_is_not_reported(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        g.repos[0]["sources"] = 1
        g.nodes.clear()
        assert "repo-empty" not in kinds(g)


class TestNothingScanned:
    def test_a_scan_that_read_no_files_is_high(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        g = callgraph.build([tmp_path])
        found = [f for f in diagnose.findings(g) if f.kind == "nothing-scanned"]
        assert found and found[0].severity == "high"

