"""The YAML writer and reader must round-trip exactly.

The call graph document is written by ``f77port graph`` and read back by
``f77port trace --graph``. If the two disagree, the trace silently ranks the
wrong files, which is the failure this feature exists to prevent. So the
round-trip is tested directly rather than through the CLI.
"""

from __future__ import annotations

import pytest

from f77port import yamlout, yamlread


class TestScalars:
    @pytest.mark.parametrize("value", [
        "plain", "with space", "a/b/c", "x.y", "under_score", "dash-name",
        "trailing.dot", "UPPER", "mixedCase123",
    ])
    def test_plain_strings_round_trip(self, value):
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    @pytest.mark.parametrize("value", [
        "no", "yes", "true", "false", "null", "none", "on", "off", "~",
    ])
    def test_reserved_words_stay_strings(self, value):
        """A string that reads as a boolean must be quoted, not converted."""
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    @pytest.mark.parametrize("value", ["0123", "1.5", "1e-8", "-42", "+7"])
    def test_number_like_strings_stay_strings(self, value):
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_real_numbers_stay_numbers(self):
        doc = {"i": 42, "f": 1.5, "neg": -3.25, "exp": 1e-8}
        back = yamlread.load(yamlout.dump(doc))
        assert back == doc
        assert isinstance(back["i"], int)
        assert isinstance(back["f"], float)

    def test_booleans_and_null(self):
        doc = {"t": True, "f": False, "n": None}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_empty_string_is_quoted(self):
        assert yamlread.load(yamlout.dump({"k": ""}))["k"] == ""

    def test_string_with_colon_is_quoted(self):
        value = "a: b"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_string_with_hash_is_quoted(self):
        value = "a # b"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_quote_and_backslash_are_escaped(self):
        value = 'he said "hi" \\ there'
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value


class TestBlockScalars:
    def test_multiline_keeps_final_newline(self):
        value = "line one\nline two\n"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_multiline_without_final_newline(self):
        value = "line one\nline two"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_blank_line_inside_is_preserved(self):
        value = "a\n\nb\n"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_indented_first_line_falls_back_to_quoting(self):
        """A literal block would eat the leading space, so it must be quoted."""
        value = " leading\nsecond"
        assert yamlread.load(yamlout.dump({"k": value}))["k"] == value

    def test_block_scalar_as_sequence_item(self):
        doc = {"notes": ["one\ntwo\n", "three"]}
        assert yamlread.load(yamlout.dump(doc)) == doc


class TestContainers:
    def test_empty_list_and_map(self):
        doc = {"l": [], "m": {}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_nested_maps(self):
        doc = {"a": {"b": {"c": 1}}}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_list_of_maps(self):
        doc = {"items": [{"n": 1, "s": "x"}, {"n": 2, "s": "y"}]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_list_of_lists(self):
        doc = {"m": [[1, 2], [3]]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_deeply_nested(self):
        doc = {"a": [{"b": [{"c": [1, 2, {"d": "e"}]}]}]}
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_insertion_order_is_preserved(self):
        doc = {"z": 1, "a": 2, "m": 3}
        text = yamlout.dump(doc)
        assert text.index("z:") < text.index("a:") < text.index("m:")

    def test_empty_document(self):
        assert yamlread.load("") is None

    def test_comments_and_markers_are_skipped(self):
        text = "---\n# a comment\nk: v\n...\n"
        assert yamlread.load(text) == {"k": "v"}


class TestRealDocument:
    def test_callgraph_shaped_document_round_trips(self):
        """The exact shape ``f77port graph`` writes must survive the trip."""
        doc = {
            "meta": {"tool": "f77port", "kind": "callgraph",
                     "roots": ["/src"], "stats": {"routines": 2}},
            "repos": [{"name": "main", "root": "/src", "kind": "makefile",
                       "lib_names": ["m", "lapack"]}],
            "routines": [
                {"name": "SPLINE", "language": "fortran",
                 "file": "/src/spline.f", "line": 2, "defined": True,
                 "calls": ["TRIDIAG"], "called_by": [],
                 "signature": "SUBROUTINE SPLINE(X, Y, N)"},
            ],
            "edges": [{"from": "SPLINE", "to": "TRIDIAG",
                       "resolved": True, "targets": ["TRIDIAG"]}],
            "unresolved": ["SPLINE -> DAXPY"],
            "notes": ["a note\nwith two lines\n"],
        }
        assert yamlread.load(yamlout.dump(doc)) == doc

    def test_dump_ends_with_one_newline(self):
        text = yamlout.dump({"k": "v"})
        assert text.endswith("\n")
        assert not text.endswith("\n\n")

    def test_dump_all_separates_documents(self):
        text = yamlout.dump_all([{"a": 1}, {"b": 2}])
        assert text.count("---") == 2
