"""build-lib end to end, plus the CLI's error and verbosity paths."""

from __future__ import annotations

import pathlib
import shutil

import pytest

needs_gcc = pytest.mark.skipif(shutil.which("gcc") is None,
                               reason="needs a native gcc")

SUN = "--sun=-g -O -KPIC -DSYSV"

#: The sample routine, read from disk. A Fortran program in a Python string
#: cannot be compiled or inspected on its own, and it drifts from the real
#: thing the tool is pointed at.
FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture()
def lib_src(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    shutil.copy(FIXTURES / "addone.f", d / "addone.f")
    return d


def test_not_a_directory(tmp_path, run_cli):
    code, _, err = run_cli(["build-lib", str(tmp_path / "nope")])
    assert code == 2 and "not a directory" in err


@needs_gcc
def test_builds_an_archive(lib_src, run_cli):
    code, out, err = run_cli(["build-lib", str(lib_src), SUN,
                              "--name", "demo"])
    assert code == 0, err
    assert (lib_src / "libdemo.a").is_file()
    assert "library :" in out


@needs_gcc
def test_name_is_normalised(lib_src, run_cli):
    """A bare name gets the lib prefix and .a suffix exactly once."""
    assert run_cli(["build-lib", str(lib_src), SUN, "--name", "libdemo.a"])[0] == 0
    assert (lib_src / "libdemo.a").is_file()


@needs_gcc
def test_prebuilt_asm_is_used_instead_of_recompiling(lib_src, run_cli):
    """A signed-off <stem>.new.x86.s must win over the Fortran source."""
    asm = lib_src / "addone.new.x86.s"
    asm.write_text(
        "\t.text\n"
        "\t.globl\taddone_\n"
        "\t.type\taddone_, @function\n"
        "addone_:\n"
        "\tmovsd\t(%rdi), %xmm0\n"
        "\taddsd\t.LC0(%rip), %xmm0\n"
        "\tmovsd\t%xmm0, (%rsi)\n"
        "\tret\n"
        "\t.section\t.rodata\n"
        "\t.align 8\n"
        ".LC0:\n"
        "\t.long\t0\n"
        "\t.long\t1072693248\n"
    )
    code, out, err = run_cli(["build-lib", str(lib_src), SUN, "--verbose"])
    assert code == 0, err
    assert "verified asm addone.new.x86.s" in out


def test_missing_compiler(tmp_path, run_cli, monkeypatch):
    d = tmp_path / "s"
    d.mkdir()
    shutil.copy(FIXTURES / "addone.f", d / "a.f")
    monkeypatch.setattr("shutil.which", lambda _: None)
    code, _, err = run_cli(["build-lib", str(d), SUN])
    assert code == 1 and "compiler not found" in err


def test_missing_ar(tmp_path, run_cli, monkeypatch):
    d = tmp_path / "s"
    d.mkdir()
    shutil.copy(FIXTURES / "addone.f", d / "a.f")
    real = shutil.which
    monkeypatch.setattr("shutil.which",
                        lambda n: None if n == "ar" else real(n))
    code, _, err = run_cli(["build-lib", str(d), SUN])
    assert code == 1 and "ar" in err


@needs_gcc
def test_compile_failure_reports_the_source(tmp_path, run_cli):
    d = tmp_path / "s"
    d.mkdir()
    (d / "bad.f").write_text("      THIS IS NOT FORTRAN AT ALL\n")
    code, _, err = run_cli(["build-lib", str(d), SUN])
    assert code == 1
    assert "build failed for bad.f" in err


@needs_gcc
def test_c_source_is_compiled_with_gcc(lib_src, run_cli):
    """A .c file in the same directory joins the archive."""
    (lib_src / "helper.c").write_text("int helper(void) { return 7; }\n")
    code, out, err = run_cli(["build-lib", str(lib_src), SUN])
    assert code == 0, err
    assert "helper.c" in out and "(C)" in out


def test_analyze_json_emits_a_mapping(tmp_path, run_cli, fixtures_dir):
    work = tmp_path / "w"
    work.mkdir()
    shutil.copy(fixtures_dir / "sample.sparc.s", work / "s.sparc.s")
    shutil.copy(fixtures_dir / "sample.x86.s", work / "s.x86.s")
    code, out, err = run_cli(["analyze", str(work), "s", SUN, "--json"])
    assert code in (0, 1), err
    assert out.lstrip().startswith("{") or '"verdict"' in out


def test_keyboard_interrupt_is_reported_as_130(monkeypatch, capsys):
    from f77port import cli

    monkeypatch.setattr(cli, "build_parser", lambda: _Interrupting())
    assert cli.main(["anything"]) == 130
    assert "interrupted" in capsys.readouterr().err


class _Interrupting:
    def parse_args(self, argv):
        import argparse

        def boom(_a):
            raise KeyboardInterrupt

        return argparse.Namespace(func=boom)


def test_verbose_sets_the_attribute_when_absent(monkeypatch):
    """main() must tolerate a parser that never declared --verbose."""
    from f77port import cli

    seen = {}

    class P:
        def parse_args(self, argv):
            import argparse
            return argparse.Namespace(func=lambda a: seen.setdefault(
                "v", a.verbose) or 0)

    monkeypatch.setattr(cli, "build_parser", lambda: P())
    assert cli.main(["--x"]) == 0
    assert seen["v"] is False

def test_sparc_reference_source_is_not_compiled(lib_src, run_cli, fixtures_dir):
    """NAME.sparc.f is the same program as NAME.f; compiling both duplicates
    every symbol and the linker refuses the archive."""
    import shutil
    shutil.copy(fixtures_dir / "sample.sparc.s", lib_src / "addone.sparc.s")
    shutil.copy(FIXTURES / "addone.f", lib_src / "addone.sparc.f")
    code, out, err = run_cli(["build-lib", str(lib_src), SUN,
                              "--name", "demo"])
    assert code == 0, err
    assert "addone.sparc.f" not in out


def test_a_verified_asm_is_used_for_its_own_stem(lib_src, run_cli):
    """The staged .new.x86.s wins over recompiling the Fortran."""
    (lib_src / "addone.new.x86.s").write_text(
        "\t.text\n\t.globl\taddone_\naddone_:\n\tret\n")
    code, out, err = run_cli(["build-lib", str(lib_src), SUN, "--name", "demo"])
    assert code == 0, err
    assert "verified: addone" in out
