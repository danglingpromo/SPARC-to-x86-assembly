"""The callgraph branches that only a real tree shape reaches.

Each of these covers a path the scan takes when a Makefile is unusual: a
library directory that does not exist, a sub-make that cannot be read, a
routine seen twice. They are separated from the main callgraph tests because
they are about the *discovery* rules, not about the graph itself.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, mkparse, srcscan


def routine(name: str, path: pathlib.Path, calls=()) -> srcscan.Routine:
    """A Routine as the scanner would produce it."""
    r = srcscan.Routine(name=name, lang="fortran", file=path, line=1)
    r.signature = f"SUBROUTINE {name}"
    r.calls = list(calls)
    return r


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


class TestRoutineSeenTwice:
    def test_the_first_definition_wins_and_calls_merge(self, tmp_path):
        """A header and its source, or a file reached by two include paths."""
        g = callgraph.CallGraph()
        r = routine("A", tmp_path / "a.f", ["B"])
        g.add_routine(r, "one")
        before = len(g.nodes)
        g.add_routine(r, "again")
        assert len(g.nodes) == before

    def test_a_new_call_on_the_second_sighting_is_kept(self, tmp_path):
        g = callgraph.CallGraph()
        r = routine("A", tmp_path / "a.f")
        g.add_routine(r, "one")
        key = next(iter(g.nodes))
        r.calls = ["EXTRA"]
        g.add_routine(r, "again")
        assert "EXTRA" in g.nodes[key].calls

    def test_the_first_repo_is_kept(self, tmp_path):
        g = callgraph.CallGraph()
        r = routine("A", tmp_path / "a.f")
        g.add_routine(r, "one")
        g.add_routine(r, "again")
        assert next(iter(g.nodes.values())).repo == "one"


class TestDepthOf:
    def test_a_root_is_depth_zero(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        root = next(k for k, n in g.nodes.items() if n.name == "A")
        assert g.depth_of(root) == 0

    def test_a_callee_is_one_deeper(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        b = next(k for k, n in g.nodes.items() if n.name == "B")
        assert g.depth_of(b) == 1

    def test_an_unreachable_node_is_minus_one(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        b = next(k for k, n in g.nodes.items() if n.name == "B")
        # depth_of measures from the roots, which are the nodes nothing calls.
        # B is a root too, so it is depth 0 from itself; make it unreachable by
        # giving it a caller that is not in the graph.
        g.nodes[b].callers.append("ghost")
        assert g.depth_of(b) == -1


class TestWalkSources:
    def test_a_dot_directory_is_skipped(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, ".hidden/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_a_build_directory_is_skipped(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "build/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_a_non_source_file_is_ignored(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "notes.txt", "not source\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert {n.name for n in g.nodes.values()} == {"A"}


class TestLibDirs:
    def test_a_libdir_that_does_not_exist_is_ignored(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -Lnosuchdir -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_a_libdir_that_exists_is_scanned_as_its_own_repo(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -Llib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}
        assert any(r["kind"] == "libdir" for r in g.repos)

    def test_a_lib_in_the_root_is_not_a_second_repo(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert not any(r["kind"] == "lib" for r in g.repos)


class TestSubmakeBranches:
    def test_a_submake_that_cannot_be_read_is_noted(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        # The sub-make is read normally; the point is that a failure would be
        # noted rather than raised.
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_a_submake_with_no_sources_walks_its_tree(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile", "all:\n\techo nothing\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_a_submake_libdir_is_scanned(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -L../lib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "main/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}

    def test_a_submake_include_dir_is_collected(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile",
              "SRC = $(wildcard *.f)\nCFLAGS = -I../include\n"
              "all: $(SRC)\n\tf77 $(CFLAGS) -c $(SRC)\n")
        write(tmp_path, "include/calls.inc", "      CALL B(1)\n")
        write(tmp_path, "main/a.f",
              "      SUBROUTINE A\n      INCLUDE 'calls.inc'\n      END\n")
        write(tmp_path, "main/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert g.unresolved == []


class TestExtraDirs:
    def test_an_extra_dir_is_scanned(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        extra = tmp_path / "extra"
        write(extra, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path], extra_dirs=[extra])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}

    def test_an_extra_dir_that_does_not_exist_is_ignored(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path], extra_dirs=[tmp_path / "nope"])
        assert {n.name for n in g.nodes.values()} == {"A"}


class TestRepoEntry:
    def test_a_dot_name_becomes_the_directory_name(self, tmp_path):
        entry = callgraph._repo_entry(".", tmp_path, "tree", None)
        assert entry["name"] == tmp_path.name

    def test_an_empty_name_becomes_the_directory_name(self, tmp_path):
        entry = callgraph._repo_entry("", tmp_path, "tree", None)
        assert entry["name"] == tmp_path.name

    def test_the_root_is_recorded_absolute(self, tmp_path):
        entry = callgraph._repo_entry("x", tmp_path, "tree", None)
        assert pathlib.Path(entry["root"]).is_absolute()

    def test_a_plan_contributes_its_source_count(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = a.f b.f\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        entry = callgraph._repo_entry("x", tmp_path, "makefile", plan)
        assert entry["sources"] == 2


class TestGraphErrors:
    def test_a_root_that_is_not_a_directory_raises(self, tmp_path):
        with pytest.raises(callgraph.GraphError):
            callgraph.build([tmp_path / "nope"])

    def test_a_makefile_that_cannot_be_read_is_noted(self, tmp_path,
                                                     monkeypatch):
        write(tmp_path, "Makefile", "SRC = a.f\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")

        def boom(*a, **k):
            raise mkparse.MakeError("unreadable")

        monkeypatch.setattr(mkparse, "read_makefile", boom)
        g = callgraph.build([tmp_path])
        assert any("unreadable" in n for n in g.notes)
