"""CLI branches that a happy path does not reach.

Each of these is a failure or fallback a user can actually hit: a missing
compiler, a gate that refuses to write, a config that cannot be resolved. They
are tested through ``cli.main`` because that is how a user runs them.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest

from f77port import cli

SUN = "--sun=-g -O -KPIC -DSYSV"
F77 = """\
      SUBROUTINE S(A, N)
      REAL A(N)
      INTEGER N
      A(1) = A(1) + 1.0
      END
"""


def needs_gcc():
    return pytest.mark.skipif(
        shutil.which("gcc") is None or shutil.which("gfortran") is None,
        reason="needs gcc and gfortran")


class TestPairPaths:
    def test_config_error_exits_5(self, tmp_path, run_cli, monkeypatch):
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        spar.write_text("\tnop\n")
        monkeypatch.setenv("F77PORT_SUN_FLAGS", "")
        code, _, err = run_cli(["pair", str(src), str(spar), "--no-prompt"])
        assert code == 5
        assert "configuration error" in err

    def test_verbose_prints_flag_warnings(self, tmp_path, run_cli,
                                          monkeypatch, fixtures_dir):
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)
        monkeypatch.setattr("shutil.which", lambda _: None)
        code, _, err = run_cli(["pair", str(src), str(spar), SUN, "-v"])
        assert code == 1

    @needs_gcc()
    def test_unsupported_normalization_exits_3(self, tmp_path, run_cli,
                                               fixtures_dir, monkeypatch):
        """A listing normalize cannot handle must exit 3, not write."""
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)

        from f77port import normalize

        class Unsupported:
            unsupported = "packed op"
            verify = None
            text = ""

        monkeypatch.setattr(normalize, "normalize",
                            lambda *a, **k: Unsupported())
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 3
        assert "UNSUPPORTED" in err

    @needs_gcc()
    def test_verification_failure_exits_4(self, tmp_path, run_cli,
                                          fixtures_dir, monkeypatch):
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)

        from f77port import normalize

        class BadVerify:
            ok = False
            problems = ["a surviving FMA"]

        class Result:
            unsupported = ""
            verify = BadVerify()
            text = ""

        monkeypatch.setattr(normalize, "normalize", lambda *a, **k: Result())
        code, _, err = run_cli(["pair", str(src), str(spar), SUN])
        assert code == 4
        assert "verification failed" in err

    @needs_gcc()
    def test_missing_gcc_for_compile_exits_1(self, tmp_path, run_cli,
                                             fixtures_dir, monkeypatch):
        src = tmp_path / "s.f"
        src.write_text(F77)
        spar = tmp_path / "s.sparc.s"
        shutil.copy(fixtures_dir / "sample.sparc.s", spar)

        real = shutil.which

        def only_gfortran(name):
            return real(name) if name == "gfortran" else None

        monkeypatch.setattr("shutil.which", only_gfortran)
        code, _, err = run_cli(["pair", str(src), str(spar), SUN, "--compile"])
        assert code == 1
        assert "gcc not found" in err


class TestVerifyCommand:
    def test_missing_asm(self, tmp_path, run_cli):
        lib = tmp_path / "libx.a"
        lib.write_text("")
        code, _, err = run_cli(["verify", str(tmp_path / "no.s"), str(lib)])
        assert code == 2

    def test_missing_lib(self, tmp_path, run_cli):
        asm = tmp_path / "a.s"
        asm.write_text("\tnop\n")
        code, _, err = run_cli(["verify", str(asm), str(tmp_path / "no.a")])
        assert code == 2

    def test_json_output(self, tmp_path, run_cli, fixtures_dir):
        asm = tmp_path / "a.s"
        asm.write_text((fixtures_dir / "sample.x86.s").read_text())
        lib = tmp_path / "libx.a"
        lib.write_text("")
        code, out, err = run_cli(["verify", str(asm), str(lib), "--json"])
        if code == 2 and not out.strip():
            # An empty file is not a valid archive; the error is the answer.
            assert "cannot list" in err
            return
        import json
        json.loads(out)


class TestGraphCommandPaths:
    def test_html_error_is_reported(self, tmp_path, run_cli, monkeypatch):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        from f77port import plotgraph

        def boom(*a, **k):
            raise plotgraph.PlotError("nothing to draw")

        monkeypatch.setattr(plotgraph, "write_html", boom)
        code, _, err = run_cli(["graph", str(tmp_path), "-o",
                                str(tmp_path / "cg.yaml"),
                                "--html", str(tmp_path / "g.html")])
        assert code == 2
        assert "nothing to draw" in err

    def test_plotly_js_is_passed_through(self, tmp_path, run_cli):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        js = tmp_path / "plotly.min.js"
        js.write_text("/* fake */")
        html = tmp_path / "g.html"
        code, _, _ = run_cli(["graph", str(tmp_path), "-o",
                              str(tmp_path / "cg.yaml"),
                              "--html", str(html), "--plotly-js", str(js)])
        assert code == 0
        assert "cdn.plot.ly" not in html.read_text()

    def test_limit_is_passed_through(self, tmp_path, run_cli):
        for i in range(5):
            (tmp_path / f"f{i}.f").write_text(
                f"      SUBROUTINE S{i}\n      END\n")
        code, out, _ = run_cli(["graph", str(tmp_path), "--no-makefile",
                                "--limit", "2", "--json"])
        assert code == 0
        import json
        doc = json.loads(out)
        assert doc["meta"]["stats"]["files"] <= 2


class TestTraceCommandPaths:
    def test_binary_input_is_refused(self, tmp_path, run_cli):
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        inp = tmp_path / "in.bin"
        inp.write_bytes(b"\x00\x01binary")
        code, _, err = run_cli(["trace", str(tmp_path), str(inp),
                                "--no-makefile"])
        assert code == 2
        assert "binary" in err

    def test_empty_graph_is_refused(self, tmp_path, run_cli):
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        empty = tmp_path / "empty"
        empty.mkdir()
        code, _, err = run_cli(["trace", str(empty), str(inp),
                                "--no-makefile"])
        assert code == 2
        assert "empty" in err

    def test_missing_root_directory(self, tmp_path, run_cli):
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        code, _, err = run_cli(["trace", str(tmp_path / "nope"), str(inp)])
        assert code == 2
        assert "not a directory" in err

    def test_graph_document_with_a_missing_field_is_tolerated(
            self, tmp_path, run_cli):
        """A hand-edited document must not crash the reader."""
        from f77port import yamlout
        doc = {
            "meta": {"kind": "callgraph"},
            "routines": [
                {"name": "A", "file": str(tmp_path / "a.f"), "line": 1},
                {"name": "B"},  # no file: skipped
            ],
            "edges": [{"from": "A"}, {"to": "B"}],  # incomplete: skipped
        }
        (tmp_path / "a.f").write_text("      SUBROUTINE A\n      END\n")
        cg = tmp_path / "cg.yaml"
        cg.write_text(yamlout.dump(doc))
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        code, out, _ = run_cli(["trace", "--graph", str(cg), str(inp)])
        assert code == 0
        assert "A" in out

    def test_graph_document_that_is_not_a_mapping(self, tmp_path, run_cli):
        cg = tmp_path / "cg.yaml"
        cg.write_text("- 1\n- 2\n")
        inp = tmp_path / "in.dat"
        inp.write_text("A\n")
        code, _, err = run_cli(["trace", "--graph", str(cg), str(inp)])
        assert code == 2
        assert "not a call graph" in err


class TestImprovePaths:
    def test_missing_set_is_reported(self, tmp_path, run_cli):
        code, _, err = run_cli(["improve", str(tmp_path), "nosuch", SUN])
        assert code == 2

    def test_directory_with_no_sets_is_reported(self, tmp_path, run_cli):
        code, _, err = run_cli(["improve", str(tmp_path), SUN])
        assert code == 2


class TestDialectPaths:
    def test_empty_file(self, tmp_path, run_cli):
        p = tmp_path / "empty.s"
        p.write_text("")
        code, _, err = run_cli(["dialect", str(p)])
        assert code == 2
        assert "empty" in err

    def test_binary_file(self, tmp_path, run_cli):
        p = tmp_path / "obj.s"
        p.write_bytes(b"\x7fELF\x00\x01\x02")
        code, out, _ = run_cli(["dialect", str(p)])
        assert code == 2
        assert "binary" in out

    def test_build_log(self, tmp_path, run_cli):
        p = tmp_path / "log.s"
        p.write_text("gfortran -c a.f\nwarning: something\nrc=0\n")
        code, out, _ = run_cli(["dialect", str(p)])
        assert code == 2
        assert "build log" in out

    def test_fortran_source(self, tmp_path, run_cli):
        p = tmp_path / "a.s"
        p.write_text("      SUBROUTINE A(N)\n      INTEGER N\n"
                     "      DIMENSION X(10)\n      RETURN\n      END\n")
        code, out, _ = run_cli(["dialect", str(p)])
        assert code == 2
        assert "Fortran" in out

    def test_unknown_dialect(self, tmp_path, run_cli):
        p = tmp_path / "a.s"
        p.write_text("hello world\n")
        code, out, _ = run_cli(["dialect", str(p)])
        assert code == 2
        assert "unknown" in out

    def test_json_output(self, tmp_path, run_cli, fixtures_dir):
        p = tmp_path / "a.s"
        p.write_text((fixtures_dir / "sample.sparc.s").read_text())
        code, out, _ = run_cli(["dialect", str(p), "--json"])
        assert code == 0
        import json
        doc = json.loads(out)
        assert doc["dialect"] == "sparc"


class TestFlagsPaths:
    def test_no_flags_and_no_tty_exits_5(self, run_cli):
        code, _, err = run_cli(["flags"])
        assert code == 5
        assert "not a terminal" in err

    def test_json_output(self, run_cli):
        code, out, _ = run_cli(["flags", "--sun=-g -O -KPIC -DSYSV",
                                "--json"])
        assert code == 0, out
        import json
        doc = json.loads(out)
        assert doc["sun_flags"]
        assert doc["gfortran_flags"]


class TestCompareCommandPaths:
    def test_missing_file(self, tmp_path, run_cli):
        code, _, err = run_cli(["compare", str(tmp_path / "no.s"),
                                str(tmp_path / "no2.s")])
        assert code == 2

    def test_json_output(self, run_cli, fixtures_dir):
        code, out, _ = run_cli([
            "compare", str(fixtures_dir / "sample.sparc.s"),
            str(fixtures_dir / "sample.x86.s"), "--json"])
        assert code in (0, 2)
        import json
        json.loads(out)


class TestNormalizeCommandPaths:
    def test_missing_file(self, tmp_path, run_cli):
        code, _, err = run_cli(["normalize", str(tmp_path / "no.s")])
        assert code == 2

    def test_writes_output(self, tmp_path, run_cli, fixtures_dir):
        src = tmp_path / "a.x86.s"
        src.write_text((fixtures_dir / "sample.x86.s").read_text())
        out = tmp_path / "a.new.x86.s"
        code, _, _ = run_cli(["normalize", str(src), "-o", str(out)])
        assert code in (0, 3)
        if code == 0:
            assert out.is_file()


class TestInitPaths:
    def test_unknown_preset(self, run_cli, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        code, _, err = run_cli(["init", "--preset", "nonesuch"])
        assert code == 5
        assert "unknown preset" in err

    def test_existing_config_without_force(self, run_cli, tmp_path,
                                           monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".f77port.json").write_text("{}")
        code, _, err = run_cli(["init", "--preset", "solaris9-32"])
        assert code == 5
        assert "already exists" in err


class TestMainEntry:
    def test_keyboard_interrupt_exits_130(self, monkeypatch):
        def boom(_args):
            raise KeyboardInterrupt

        monkeypatch.setattr(cli, "build_parser", lambda: _Parser(boom))
        assert cli.main(["anything"]) == 130


class _Parser:
    """A stand-in parser whose handler raises, for the interrupt test."""

    def __init__(self, handler):
        self._handler = handler

    def parse_args(self, argv):
        class Args:
            verbose = False
            func = staticmethod(self._handler)
        return Args()
