"""The call graph must resolve names across languages and follow libraries.

The two things that make this feature worth having are tested here: a Fortran
call reaching a C function through the compiler's underscore convention, and a
routine inside a linked library being reachable at all.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def tree(tmp_path):
    """A small program: Fortran main -> Fortran spline -> C helper."""
    write(tmp_path, "main.f", """\
      PROGRAM MAIN
      CALL SPLINE(1.0, 2)
      END
""")
    write(tmp_path, "spline.f", """\
      SUBROUTINE SPLINE(X, N)
      REAL X
      INTEGER N
      CALL HELPER(N)
      END
""")
    write(tmp_path, "helper.c", """\
void helper(int n)
{
    return;
}
""")
    return tmp_path


class TestResolution:
    def test_fortran_to_fortran(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        names = {n.name for n in g.nodes.values()}
        assert {"MAIN", "SPLINE", "helper"} <= names
        main = next(n for n in g.nodes.values() if n.name == "MAIN")
        assert main.calls == ["SPLINE"]

    def test_fortran_call_reaches_c_function(self, tree):
        """CALL HELPER must land on helper(), via the underscore convention."""
        g = callgraph.build([tree], follow_makefile=False)
        spline = next(n for n in g.nodes.values() if n.name == "SPLINE")
        helper = next(n for n in g.nodes.values() if n.name == "helper")
        assert helper.key in spline.callers or any(
            e.src == spline.key and helper.key in e.targets for e in g.edges)

    def test_case_insensitive_fortran(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL B(1)
      END
""")
        write(tmp_path, "b.f", """\
      SUBROUTINE b(N)
      INTEGER N
      END
""")
        g = callgraph.build([tmp_path], follow_makefile=False)
        a = next(n for n in g.nodes.values() if n.name == "A")
        edge = next(e for e in g.edges if e.src == a.key)
        assert edge.resolved

    def test_unresolved_call_is_kept(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL DGTSV(1, 2)
      END
""")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert any("DGTSV" in u for u in g.unresolved)

    def test_ambiguous_name_keeps_every_definition(self, tmp_path):
        write(tmp_path, "a.f", """\
      SUBROUTINE A
      CALL DUP(1)
      END
""")
        write(tmp_path, "b.f", """\
      SUBROUTINE DUP(N)
      INTEGER N
      END
""")
        write(tmp_path, "c.f", """\
      SUBROUTINE DUP(N)
      INTEGER N
      END
""")
        g = callgraph.build([tmp_path], follow_makefile=False)
        a = next(n for n in g.nodes.values() if n.name == "A")
        edge = next(e for e in g.edges if e.src == a.key)
        assert len(edge.targets) == 2


class TestQueries:
    def test_roots_are_routines_nothing_calls(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        roots = {g.nodes[k].name for k in g.roots()}
        assert "MAIN" in roots
        assert "SPLINE" not in roots

    def test_reachable_from(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        main = next(k for k, n in g.nodes.items() if n.name == "MAIN")
        reachable = {g.nodes[k].name for k in g.reachable_from([main])}
        assert {"MAIN", "SPLINE", "helper"} <= reachable

    def test_callers_of(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        helper = next(k for k, n in g.nodes.items() if n.name == "helper")
        callers = {g.nodes[k].name for k in g.callers_of(helper)}
        assert "SPLINE" in callers
        assert "MAIN" in callers

    def test_depth_of(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        main = next(k for k, n in g.nodes.items() if n.name == "MAIN")
        assert g.depth_of(main) == 0

    def test_stats(self, tree):
        g = callgraph.build([tree], follow_makefile=False)
        stats = g.stats()
        assert stats["routines"] == 3
        assert stats["files"] == 3


class TestMakefileFollowing:
    def test_library_directory_is_scanned(self, tmp_path):
        """A routine in a -L directory must be in the graph."""
        write(tmp_path, "Makefile", """\
SRC = main.f
LIBS = -Llibmath -lmath

prog: $(SRC)
\tgfortran -o prog $(SRC) $(LIBS)
""")
        write(tmp_path, "main.f", """\
      PROGRAM MAIN
      CALL TRIDIAG(1)
      END
""")
        write(tmp_path, "libmath/tridiag.f", """\
      SUBROUTINE TRIDIAG(N)
      INTEGER N
      END
""")
        g = callgraph.build([tmp_path])
        names = {n.name for n in g.nodes.values()}
        assert "TRIDIAG" in names
        assert len(g.repos) >= 2

    def test_file_not_in_the_makefile_is_excluded(self, tmp_path):
        write(tmp_path, "Makefile", "SRC = used.f\nprog: $(SRC)\n")
        write(tmp_path, "used.f", "      SUBROUTINE USED\n      END\n")
        write(tmp_path, "unused.f", "      SUBROUTINE UNUSED\n      END\n")
        g = callgraph.build([tmp_path])
        names = {n.name for n in g.nodes.values()}
        assert "USED" in names
        assert "UNUSED" not in names

    def test_no_makefile_scans_everything(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}

    def test_extra_dirs_are_included(self, tmp_path):
        write(tmp_path, "src/a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "extra/b.f", "      SUBROUTINE B\n      END\n")
        g = callgraph.build([tmp_path / "src"],
                            extra_dirs=[tmp_path / "extra"])
        assert {n.name for n in g.nodes.values()} == {"A", "B"}

    def test_build_directories_are_skipped(self, tmp_path):
        write(tmp_path, "a.f", "      SUBROUTINE A\n      END\n")
        write(tmp_path, "build/b.f", "      SUBROUTINE B\n      END\n")
        write(tmp_path, ".git/c.f", "      SUBROUTINE C\n      END\n")
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert {n.name for n in g.nodes.values()} == {"A"}

    def test_not_a_directory_raises(self, tmp_path):
        with pytest.raises(callgraph.GraphError):
            callgraph.build([tmp_path / "nope"])

    def test_empty_tree_gives_empty_graph(self, tmp_path):
        g = callgraph.build([tmp_path], follow_makefile=False)
        assert g.nodes == {}
