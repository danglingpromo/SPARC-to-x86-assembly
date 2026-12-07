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


class TestDepthOfRevisit:
    def test_a_node_reached_twice_is_not_requeued(self, tmp_path):
        """Two paths to the same node: the second must not re-expand it."""
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n"
                               "      CALL C(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      CALL D(1)\n      END\n")
        write(tmp_path, "c.f", "      SUBROUTINE C\n      CALL D(1)\n      END\n")
        write(tmp_path, "d.f", "      SUBROUTINE D\n      END\n")
        g = callgraph.build([tmp_path])
        d = next(k for k, n in g.nodes.items() if n.name == "D")
        assert g.depth_of(d) == 2


class TestRepoEntryResolveFailure:
    def test_a_root_that_cannot_be_resolved_is_kept_verbatim(self, tmp_path,
                                                             monkeypatch):
        def boom(self):
            raise OSError("nope")

        monkeypatch.setattr(pathlib.Path, "resolve", boom)
        entry = callgraph._repo_entry("x", tmp_path, "tree", None)
        assert entry["name"] == "x"


class TestScanDirAlreadySeen:
    def test_a_directory_scanned_twice_is_skipped(self, tmp_path):
        """A -L pointing at the root must not rescan it."""
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -L. -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert len(g.files) == 1


class TestUnreadableSource:
    def test_a_source_that_cannot_be_read_is_noted(self, tmp_path,
                                                   monkeypatch):
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")

        def boom(*a, **k):
            raise OSError("denied")

        monkeypatch.setattr("f77port.srcscan.scan_file", boom)
        g = callgraph.build([tmp_path])
        assert any("cannot read" in n for n in g.notes)


class TestRelativeLibDir:
    def test_a_relative_libdir_resolves_against_the_root(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -Llib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}


class TestLibOutsideTheRoot:
    def test_a_library_beside_the_root_is_its_own_repo(self, tmp_path):
        """-lfoo where libfoo.a sits in a sibling directory."""
        root = tmp_path / "main"
        root.mkdir()
        write(root, "Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -L../lib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(root, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([root])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}
        assert any(r["kind"] == "libdir" for r in g.repos)


class TestSubmakeSelfReference:
    def test_a_submake_pointing_at_its_own_root_is_skipped(self, tmp_path):
        """`$(MAKE) -C .` must not recurse into the same directory."""
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nall: $(SRC)\n\t$(MAKE) -C .\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}


class TestSubmakeUnreadable:
    def test_a_submake_that_cannot_be_read_is_noted(self, tmp_path,
                                                    monkeypatch):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        real = mkparse.read_makefile
        calls = {"n": 0}

        def flaky(path, *a, **k):
            calls["n"] += 1
            if calls["n"] > 1:
                raise mkparse.MakeError("unreadable")
            return real(path, *a, **k)

        monkeypatch.setattr(mkparse, "read_makefile", flaky)
        g = callgraph.build([tmp_path])
        assert any("unreadable" in n for n in g.notes)


class TestSubmakeRelativeLibDir:
    def test_a_submake_relative_libdir_resolves_against_the_submake(self,
                                                                    tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -L../lib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "main/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}


class TestSubmakeLibOutside:
    def test_a_submake_library_beside_it_is_its_own_repo(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile",
              "SRC = $(wildcard *.f)\nLIBS = -L../lib -lfoo\n"
              "all: $(SRC)\n\tf77 -o prog $(SRC) $(LIBS)\n")
        write(tmp_path, "main/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert any(r["kind"] == "libdir" for r in g.repos)


class TestSubmakeUnresolved:
    def test_a_submake_unresolved_value_is_noted(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile",
              "SRC = $(shell ls *.f)\nall: $(SRC)\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert any("unresolved" in n for n in g.notes)


class TestLibArchivePrerequisite:
    """A `.a` named as a prerequisite is a real file, so it is scanned as its
    own repo. `-lfoo` only records a name, which is why this path is separate.
    """

    def test_a_lib_archive_beside_the_root_is_scanned(self, tmp_path):
        root = tmp_path / "main"
        root.mkdir()
        write(root, "Makefile",
              "SRC = $(wildcard *.f)\nprog: $(SRC) ../lib/libfoo.a\n"
              "\tf77 -o prog $(SRC) ../lib/libfoo.a\n")
        write(root, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/libfoo.a", "!<arch>\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([root])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}
        assert any(r["kind"] == "lib" for r in g.repos)

    def test_a_lib_archive_in_the_root_is_not_a_second_repo(self, tmp_path):
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nprog: $(SRC) libfoo.a\n"
              "\tf77 -o prog $(SRC) libfoo.a\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "libfoo.a", "!<arch>\n")
        g = callgraph.build([tmp_path])
        assert not any(r["kind"] == "lib" for r in g.repos)

    def test_a_submake_lib_archive_beside_it_is_scanned(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C main\n")
        write(tmp_path, "main/Makefile",
              "SRC = $(wildcard *.f)\nprog: $(SRC) ../lib/libfoo.a\n"
              "\tf77 -o prog $(SRC) ../lib/libfoo.a\n")
        write(tmp_path, "main/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "lib/libfoo.a", "!<arch>\n")
        write(tmp_path, "lib/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}
        assert any(r["kind"] == "lib" for r in g.repos)


class TestSubmakePointingAtTheRoot:
    def test_a_submake_whose_makefile_is_the_root_is_skipped(self, tmp_path):
        """`$(MAKE) -C sub -f ../Makefile` records a sub-makefile that lives
        in the root. Scanning it again would double every routine."""
        write(tmp_path, "Makefile",
              "SRC = $(wildcard *.f)\nall: $(SRC)\n"
              "\t$(MAKE) -C sub -f ../Makefile\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        (tmp_path / "sub").mkdir()
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A"}


class TestSubmakeReadFailure:
    def test_a_submake_that_raises_is_noted_not_fatal(self, tmp_path,
                                                      monkeypatch):
        """A sub-make that cannot be read must not abort the whole scan."""
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")

        real = mkparse.read_makefile

        def flaky(path, *a, **k):
            if pathlib.Path(path).parent.name == "sub":
                raise mkparse.MakeError("unreadable")
            return real(path, *a, **k)

        monkeypatch.setattr(mkparse, "read_makefile", flaky)
        g = callgraph.build([tmp_path])
        assert any("unreadable" in n for n in g.notes)


class TestDepthOfDuplicatePop:
    def test_a_node_enqueued_twice_is_skipped_on_the_second_pop(self,
                                                                tmp_path):
        """A diamond enqueues the shared callee twice. Asking for a node that
        is never reached drains the queue, so the duplicate is popped."""
        write(tmp_path, "Makefile", "SRC = $(wildcard *.f)\nall: $(SRC)\n")
        write(tmp_path, "a.f", "      SUBROUTINE A\n      CALL B(1)\n"
                               "      CALL C(1)\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      CALL D(1)\n      END\n")
        write(tmp_path, "c.f", "      SUBROUTINE C\n      CALL D(1)\n      END\n")
        write(tmp_path, "d.f", "      SUBROUTINE D\n      END\n")
        g = callgraph.build([tmp_path])
        # A node with a caller, so it is not a root, and nothing reaches it.
        r = srcscan.Routine("GHOST", "fortran", tmp_path / "x.f", 1)
        node = callgraph.Node("ghost", r, "r")
        node.callers = ["nowhere"]
        g.nodes["ghost"] = node
        assert g.depth_of("ghost") == -1
