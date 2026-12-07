"""``f77port graph`` and ``f77port trace`` driven through the real CLI.

These are the commands a user actually types, so they are tested the way a user
runs them: in-process, with stdin detached, from a temporary directory.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from f77port import yamlread


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def project(tmp_path):
    write(tmp_path, "main.f", """\
      PROGRAM MAIN
      REAL X(100), TOL
      INTEGER N
      READ(5,*) N, TOL
      CALL SPLINE(X, N, TOL)
      END
""")
    write(tmp_path, "spline.f", """\
      SUBROUTINE SPLINE(X, N, TOL)
      REAL X(N), TOL
      INTEGER N
      CALL TRIDIAG(X, N, TOL)
      END
""")
    write(tmp_path, "lib/tridiag.f", """\
      SUBROUTINE TRIDIAG(A, N, TOL)
      REAL A(N), TOL
      INTEGER N
      IF (TOL .LT. 1.0E-8) TOL = 1.0E-8
      END
""")
    return tmp_path


class TestGraphCommand:
    def test_writes_a_yaml_document(self, run_cli, project):
        out = project / "cg.yaml"
        code, stdout, _ = run_cli(["graph", str(project), "-o", str(out)])
        assert code == 0, stdout
        assert out.is_file()
        doc = yamlread.load(out.read_text())
        assert doc["meta"]["kind"] == "callgraph"

    def test_document_lists_every_routine(self, run_cli, project):
        out = project / "cg.yaml"
        run_cli(["graph", str(project), "-o", str(out)])
        doc = yamlread.load(out.read_text())
        names = {r["name"] for r in doc["routines"]}
        assert {"MAIN", "SPLINE", "TRIDIAG"} <= names

    def test_document_records_edges(self, run_cli, project):
        out = project / "cg.yaml"
        run_cli(["graph", str(project), "-o", str(out)])
        doc = yamlread.load(out.read_text())
        pairs = {(e["from"], e["to"]) for e in doc["edges"]}
        assert ("MAIN", "SPLINE") in pairs

    def test_json_output(self, run_cli, project):
        code, stdout, _ = run_cli(["graph", str(project), "--json"])
        assert code == 0
        doc = json.loads(stdout)
        assert doc["meta"]["kind"] == "callgraph"

    def test_html_output(self, run_cli, project):
        html = project / "g.html"
        code, _, _ = run_cli(["graph", str(project), "-o",
                              str(project / "cg.yaml"), "--html", str(html)])
        assert code == 0
        assert "Plotly.newPlot" in html.read_text()

    def test_mermaid_output(self, run_cli, project):
        mmd = project / "g.mmd"
        code, _, _ = run_cli(["graph", str(project), "-o",
                              str(project / "cg.yaml"), "--mermaid", str(mmd)])
        assert code == 0
        assert mmd.read_text().startswith("flowchart TD")

    def test_mermaid_max_nodes_flag(self, run_cli, project):
        mmd = project / "g.mmd"
        code, _, _ = run_cli(["graph", str(project), "-o",
                              str(project / "cg.yaml"), "--mermaid", str(mmd),
                              "--mermaid-max-nodes", "1"])
        assert code == 0
        assert "showing 1 of" in mmd.read_text()

    def test_summary_breaks_routines_down_by_repo(self, run_cli, project):
        code, out, _ = run_cli(["graph", str(project), "-o",
                                str(project / "cg.yaml")])
        assert code == 0
        # A total that moved between runs says nothing about which tree moved.
        assert "routines  (" in out

    def test_digest_prints_a_typeable_code(self, run_cli, project):
        code, out, _ = run_cli(["graph", str(project), "--digest"])
        assert code == 0
        first = out.strip().splitlines()[0]
        # Four groups of four, from an alphabet with no confusable characters.
        assert len(first) == 19 and first.count("-") == 3
        assert not set(first) & set("ILOUilou")

    def test_digest_writes_no_files(self, run_cli, project):
        before = {p.name for p in project.iterdir()}
        code, _, _ = run_cli(["graph", str(project), "--digest"])
        assert code == 0
        assert {p.name for p in project.iterdir()} == before

    def test_digest_does_not_suppress_the_outputs_it_is_given(self, run_cli,
                                                              project):
        """`--digest -o g.yaml --html g.html` must write both. Returning early
        made the command succeed and produce nothing."""
        code, out, _ = run_cli(["graph", str(project), "--digest",
                                "-o", str(project / "g.yaml"),
                                "--html", str(project / "g.html"),
                                "--mermaid", str(project / "g.mmd")])
        assert code == 0
        assert (project / "g.yaml").is_file()
        assert (project / "g.html").is_file()
        assert (project / "g.mmd").is_file()
        assert "routines=" in out

    def test_plain_graph_still_writes_the_default_file(self, run_cli, project):
        code, _, _ = run_cli(["graph", "."], cwd=project)
        assert code == 0
        assert (project / "callgraph.yaml").is_file()

    def test_digest_ignores_where_the_tree_lives(self, run_cli, project,
                                                 tmp_path_factory):
        """Two machines that scanned the same tree must print the same line,
        so the absolute path cannot be part of the fingerprint."""
        import shutil
        # A sibling, not a child: copying into the tree would scan the copy.
        other = tmp_path_factory.mktemp("elsewhere") / "tree"
        shutil.copytree(project, other)
        _, first, _ = run_cli(["graph", str(project), "--digest"])
        _, second, _ = run_cli(["graph", str(other), "--digest"])
        assert first == second

    def test_digest_changes_when_a_routine_is_added(self, run_cli, project):
        _, before, _ = run_cli(["graph", str(project), "--digest"])
        (project / "extra.f").write_text(
            "      SUBROUTINE EXTRA(N)\n      INTEGER N\n      END\n")
        _, after, _ = run_cli(["graph", str(project), "--digest"])
        assert before != after

    def test_digest_changes_when_a_call_is_added(self, run_cli, project):
        """Same routine count, different structure: the counts alone would
        call these two graphs identical."""
        _, before, _ = run_cli(["graph", str(project), "--digest"])
        (project / "extra.f").write_text(
            "      SUBROUTINE EXTRA(N)\n      INTEGER N\n"
            "      CALL OTHER(N)\n      END\n")
        (project / "other.f").write_text(
            "      SUBROUTINE OTHER(N)\n      INTEGER N\n      END\n")
        _, after, _ = run_cli(["graph", str(project), "--digest"])
        assert before != after

    def test_check_accepts_the_matching_code(self, run_cli, project):
        _, out, _ = run_cli(["graph", str(project), "--digest"])
        code = out.strip().splitlines()[0]
        status, out, _ = run_cli(["graph", str(project), "--check", code])
        assert status == 0
        assert "match" in out

    def test_check_accepts_a_code_typed_with_confusables(self, run_cli,
                                                         project):
        """A person reading a screen types O for 0 and I or L for 1. Crockford
        base32 exists so that still matches."""
        _, out, _ = run_cli(["graph", str(project), "--digest"])
        code = out.strip().splitlines()[0]
        typed = code.lower().replace("-", " ")
        typed = typed.replace("0", "o").replace("1", "i")
        status, _, _ = run_cli(["graph", str(project), "--check", typed])
        assert status == 0

    def test_check_rejects_a_different_code(self, run_cli, project):
        status, out, _ = run_cli(["graph", str(project), "--check",
                                  "AAAA-BBBB-CCCC-DDDD"])
        assert status == 1
        assert "DIFFERENT" in out

    def test_check_rejects_a_code_of_the_wrong_length(self, run_cli, project):
        status, _, err = run_cli(["graph", str(project), "--check", "ABC"])
        assert status == 2
        assert "16 characters" in err

    def test_no_makefile_flag(self, run_cli, project):
        code, _, _ = run_cli(["graph", str(project), "--no-makefile",
                              "-o", str(project / "cg.yaml")])
        assert code == 0

    def test_missing_directory_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["graph", str(tmp_path / "nope")])
        assert code == 2
        assert "not a directory" in err

    def test_empty_tree_is_refused(self, run_cli, tmp_path):
        code, _, err = run_cli(["graph", str(tmp_path)])
        assert code == 2
        assert "no Fortran or C routines" in err

    def test_also_adds_a_tree(self, run_cli, project, tmp_path):
        extra = tmp_path / "extra"
        write(extra, "x.f", "      SUBROUTINE EXTRA\n      END\n")
        out = project / "cg.yaml"
        code, _, _ = run_cli(["graph", str(project), "--also", str(extra),
                              "-o", str(out)])
        assert code == 0
        doc = yamlread.load(out.read_text())
        assert "EXTRA" in {r["name"] for r in doc["routines"]}

    def test_summary_is_printed(self, run_cli, project):
        code, stdout, _ = run_cli(["graph", str(project), "-o",
                                   str(project / "cg.yaml")])
        assert code == 0
        assert "routines :" in stdout
        assert "files    :" in stdout


class TestTraceCommand:
    def test_ranks_the_named_routine(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        code, stdout, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile"])
        assert code == 0, stdout
        assert "SPLINE" in stdout
        assert "files to look at" in stdout

    def test_json_output(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        code, stdout, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile", "--json"])
        assert code == 0
        doc = json.loads(stdout)
        assert doc["candidates"][0]["routine"] == "SPLINE"

    def test_yaml_output(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        out = project / "trace.yaml"
        code, _, _ = run_cli(["trace", str(project), str(inp),
                              "--no-makefile", "-o", str(out)])
        assert code == 0
        doc = yamlread.load(out.read_text())
        assert doc["candidates"][0]["routine"] == "SPLINE"

    def test_graph_document_is_reused(self, run_cli, project):
        """--graph must give the same answer as scanning the tree."""
        cg = project / "cg.yaml"
        run_cli(["graph", str(project), "-o", str(cg)])
        inp = write(project, "in.dat", "SPLINE\n")

        _, from_tree, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile", "--json"])
        _, from_doc, _ = run_cli(["trace", "--graph", str(cg), str(inp),
                                  "--json"])
        a = json.loads(from_tree)["candidates"][0]["routine"]
        b = json.loads(from_doc)["candidates"][0]["routine"]
        assert a == b == "SPLINE"

    def test_missing_input_is_refused(self, run_cli, project):
        code, _, err = run_cli(["trace", str(project),
                                str(project / "nope.dat")])
        assert code == 2
        assert "no such input file" in err

    def test_no_roots_and_no_graph_is_refused(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        code, _, err = run_cli(["trace", str(inp)])
        assert code == 2
        assert "at least one DIR" in err

    def test_bad_graph_document_is_refused(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        bad = write(project, "bad.yaml", "meta:\n  kind: somethingelse\n")
        code, _, err = run_cli(["trace", "--graph", str(bad), str(inp)])
        assert code == 2
        assert "not a call graph" in err

    def test_show_limits_the_list(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        code, stdout, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile", "-n", "1", "--json"])
        assert code == 0
        assert len(json.loads(stdout)["candidates"]) == 1

    def test_nothing_matches_exits_nonzero(self, run_cli, project):
        inp = write(project, "in.dat", "the and for\n")
        code, stdout, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile"])
        assert code == 2
        assert "no routine" in stdout

    def test_files_only_prints_paths_and_nothing_else(self, run_cli, project):
        inp = write(project, "in.dat", "SPLINE\n")
        code, stdout, _ = run_cli(["trace", str(project), str(inp),
                                   "--no-makefile", "--files-only"])
        assert code == 0
        lines = [ln for ln in stdout.splitlines() if ln.strip()]
        assert lines
        for line in lines:
            assert line.endswith(".f"), line
        assert "score" not in stdout


class TestRepoNaming:
    def test_a_dot_root_is_named_after_the_directory(self, run_cli, project,
                                                     monkeypatch):
        """`graph .` must not record the repo name as "."."""
        monkeypatch.chdir(project)
        out = project / "cg.yaml"
        code, _, _ = run_cli(["graph", ".", "-o", str(out)])
        assert code == 0
        doc = yamlread.load(out.read_text())
        assert doc["repos"][0]["name"] == project.name
        assert doc["repos"][0]["root"] == str(project.resolve())


class TestHelp:
    def test_graph_help(self, run_cli):
        code, out, _ = run_cli(["graph", "--help"])
        assert code == 0
        assert "usage:" in out
        assert "--mermaid" in out

    def test_trace_help(self, run_cli):
        code, out, _ = run_cli(["trace", "--help"])
        assert code == 0
        assert "usage:" in out
        assert "--graph" in out

    def test_top_level_help_lists_both(self, run_cli):
        code, out, _ = run_cli(["--help"])
        assert code == 0
        assert "graph" in out
        assert "trace" in out
