"""Nested Makefiles: a project laid out as main/ + liba/ + libb/.

This is the layout that produced "20000 routines, 12000 unresolved calls" on a
real tree. The top-level Makefile only recursed; the sources lived one level
down, so the graph held the top-level routine and nothing else, and every call
into a library was unresolved.

Three separate bugs had to be fixed for this to work:

* a sub-make's sources were merged into the parent plan, where its relative
  paths resolved against the wrong root;
* a relative ``-L`` was stored verbatim, so ``-L../liba`` in ``main/Makefile``
  pointed at nothing;
* a sub-make reached through an ``include`` was dropped entirely.
"""

from __future__ import annotations

import pathlib

import pytest

from f77port import callgraph, mkparse


def write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def nested(tmp_path):
    """Top-level Makefile recurses into main/, which links liba/ and libb/."""
    write(tmp_path, "Makefile", """\
FC = gfortran
all:
\t$(MAKE) -C main
""")
    write(tmp_path, "main/Makefile", """\
SRC = $(wildcard *.f)
prog: $(SRC)
\t$(FC) -o prog $(SRC) -L../liba -la -L../libb -lb
""")
    write(tmp_path, "liba/Makefile", """\
SRC = $(wildcard *.f)
liba.a: $(SRC)
\tar rcs $@ $(SRC:.f=.o)
""")
    write(tmp_path, "libb/Makefile", """\
SRC = $(wildcard *.f)
libb.a: $(SRC)
\tar rcs $@ $(SRC:.f=.o)
""")
    write(tmp_path, "main/m.f", """\
      PROGRAM M
      CALL A1(1)
      CALL B1(1)
      END
""")
    write(tmp_path, "liba/a1.f", """\
      SUBROUTINE A1(N)
      INTEGER N
      END
""")
    write(tmp_path, "libb/b1.f", """\
      SUBROUTINE B1(N)
      INTEGER N
      END
""")
    return tmp_path


class TestNestedLayout:
    def test_every_routine_is_found(self, nested):
        g = callgraph.build([nested])
        names = {n.name for n in g.nodes.values()}
        assert {"M", "A1", "B1"} <= names

    def test_every_call_resolves(self, nested):
        g = callgraph.build([nested])
        assert g.unresolved == []

    def test_the_libraries_are_separate_repos(self, nested):
        g = callgraph.build([nested])
        kinds = {r["kind"] for r in g.repos}
        assert "submake" in kinds

    def test_a_routine_records_which_repo_it_came_from(self, nested):
        g = callgraph.build([nested])
        a1 = next(n for n in g.nodes.values() if n.name == "A1")
        assert a1.repo == "liba"

    def test_the_top_level_routine_is_not_credited_with_library_sources(
            self, nested):
        """The parent plan must not absorb a sub-make's relative paths."""
        plan = mkparse.read_makefile(nested / "Makefile")
        assert plan.sources == []
        assert plan.submakefiles


class TestRelativeLibDir:
    def test_a_relative_dash_l_resolves_against_its_own_makefile(self, nested):
        plan = mkparse.read_makefile(nested / "main/Makefile")
        assert str(nested / "liba") in plan.lib_dirs
        assert str(nested / "libb") in plan.lib_dirs

    def test_a_relative_dash_l_is_not_left_verbatim(self, nested):
        plan = mkparse.read_makefile(nested / "main/Makefile")
        assert "../liba" not in plan.lib_dirs

    def test_an_absolute_dash_l_is_kept(self, tmp_path):
        write(tmp_path, "Makefile", "prog:\n\tgcc -o prog -L/opt/lib -lfoo\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert "/opt/lib" in plan.lib_dirs

    def test_a_dash_l_in_a_variable_resolves_too(self, tmp_path):
        write(tmp_path, "sub/Makefile", "LIBS = -L../lib -lfoo\n")
        plan = mkparse.read_makefile(tmp_path / "sub/Makefile")
        assert str(tmp_path / "lib") in plan.lib_dirs


class TestSubMakeThroughInclude:
    def test_a_submake_reached_from_an_include_is_kept(self, tmp_path):
        """A top-level Makefile that only does `include build.mk`."""
        write(tmp_path, "build.mk", "all:\n\t$(MAKE) -C lib\n")
        write(tmp_path, "Makefile", "include build.mk\n")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        write(tmp_path, "lib/a.f", "      SUBROUTINE A\n      END\n")
        plan = mkparse.read_makefile(tmp_path / "Makefile")
        assert any(p.parent.name == "lib" for p in plan.submakefiles)

    def test_the_include_chain_still_finds_the_routine(self, tmp_path):
        write(tmp_path, "build.mk", "all:\n\t$(MAKE) -C lib\n")
        write(tmp_path, "Makefile", "include build.mk\n")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        write(tmp_path, "lib/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert "A" in {n.name for n in g.nodes.values()}


class TestSubMakeDepth:
    def test_two_levels_of_recursion(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C mid\n")
        write(tmp_path, "mid/Makefile", "all:\n\t$(MAKE) -C deep\n")
        write(tmp_path, "mid/deep/Makefile", "SRC = $(wildcard *.f)\n")
        write(tmp_path, "mid/deep/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert "A" in {n.name for n in g.nodes.values()}

    def test_a_submake_cycle_terminates(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C sub\n")
        write(tmp_path, "sub/Makefile", "all:\n\t$(MAKE) -C ..\n")
        write(tmp_path, "sub/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])  # must terminate
        assert "A" in {n.name for n in g.nodes.values()}

    def test_a_submake_with_no_sources_falls_back_to_a_walk(self, tmp_path):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C lib\n")
        write(tmp_path, "lib/Makefile", "FC = gfortran\n")
        write(tmp_path, "lib/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert "A" in {n.name for n in g.nodes.values()}

    def test_a_submake_that_cannot_be_read_is_noted(self, tmp_path, monkeypatch):
        write(tmp_path, "Makefile", "all:\n\t$(MAKE) -C lib\n")
        write(tmp_path, "lib/Makefile", "SRC = a.f\n")
        write(tmp_path, "lib/a.f", "      SUBROUTINE A\n      END\n")
        real = pathlib.Path.read_text

        def guarded(self, *a, **k):
            if self.name == "Makefile" and self.parent.name == "lib":
                raise OSError("nope")
            return real(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "read_text", guarded)
        g = callgraph.build([tmp_path])
        assert any("lib" in n for n in g.notes)


class TestNoDuplicateScan:
    def test_a_library_reached_twice_is_scanned_once(self, tmp_path):
        """-L and a sub-make can name the same directory."""
        write(tmp_path, "Makefile", """\
all:
\t$(MAKE) -C lib
\t$(MAKE) -C lib
""")
        write(tmp_path, "lib/Makefile", "SRC = $(wildcard *.f)\n")
        write(tmp_path, "lib/a.f", "      SUBROUTINE A\n      END\n")
        g = callgraph.build([tmp_path])
        assert len([n for n in g.nodes.values() if n.name == "A"]) == 1
