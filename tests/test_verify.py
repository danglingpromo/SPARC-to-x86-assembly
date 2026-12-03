"""The archive check: does the .a contain the guard the assembly inserts?

The failure this exists to catch is quiet. build-lib prefers NAME.new.x86.s
when it exists and silently falls back to compiling the Fortran when it does
not, so a stale or missing listing gives you a plain archive that links, runs,
and is not the code that was checked. The guard is the discriminator: only
normalized assembly emits stmxcsr/ldmxcsr.
"""

from __future__ import annotations

import pathlib
import shutil

import pytest

from f77port import verify

needs_toolchain = pytest.mark.skipif(
    shutil.which("gcc") is None or shutil.which("gfortran") is None
    or shutil.which("ar") is None or shutil.which("objdump") is None,
    reason="needs gcc, gfortran, ar and objdump")


def _archive(tmp_path, asm_text, fortran_text, *, from_fortran=False,
             asm_override=None):
    """Build an archive and return (asm_path, lib_path).

    ``from_fortran`` builds the object from the Fortran instead of the
    assembly -- that is the silent fallback build-lib takes when the listing is
    missing, and the case the check exists to catch.
    """
    asm = tmp_path / "t.new.x86.s"
    asm.write_text(asm_text)
    src = tmp_path / "t.f"
    src.write_text(fortran_text)
    obj = tmp_path / "t.o"
    import subprocess
    if from_fortran:
        subprocess.run(["gfortran", "-O1", "-g", "-c", str(src),
                        "-o", str(obj)], check=True)
    else:
        # asm_override builds the object from a different listing than the one
        # being verified, which is how a count mismatch is produced.
        built = asm
        if asm_override is not None:
            built = tmp_path / "other.s"
            built.write_text(asm_override)
        subprocess.run(["gcc", "-c", "-g", str(built), "-o", str(obj)],
                       check=True)
    lib = tmp_path / "libt.a"
    subprocess.run(["ar", "rcs", str(lib), str(obj)], check=True)
    return asm, lib


def test_missing_asm_is_an_error(tmp_path):
    with pytest.raises(verify.VerifyError, match="no such assembly"):
        verify.verify(tmp_path / "nope.s", tmp_path / "nope.a")


def test_missing_lib_is_an_error(tmp_path):
    asm = tmp_path / "t.s"
    asm.write_text("\tnop\n")
    with pytest.raises(verify.VerifyError, match="no such archive"):
        verify.verify(asm, tmp_path / "nope.a")


def test_guard_counting_ignores_comments(tmp_path):
    """A mention in a comment is not a guard."""
    asm = tmp_path / "t.s"
    asm.write_text("# stmxcsr -16(%rbp) in a comment\n\tret\n")
    assert verify._count_guards(asm.read_text()) == (0, 0)


def test_guard_counting_finds_save_and_restore():
    text = "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n\tret\n"
    assert verify._count_guards(text) == (1, 1)


@needs_toolchain
def test_archive_without_guard_is_a_mismatch(tmp_path, fixtures_dir):
    """The plain build: assembly has the guard, the archive does not."""
    asm_text = (fixtures_dir / "sample.x86.s").read_text()
    asm_text = ("# f77port normalized assembly\n"
                "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n" + asm_text)
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran, from_fortran=True)
    res = verify.verify(asm, lib)
    assert not res.ok
    assert any("built from the Fortran" in p for p in res.problems)


@needs_toolchain
def test_archive_with_the_guard_matches(tmp_path, fixtures_dir):
    asm_text = (fixtures_dir / "sample.x86.s").read_text()
    asm_text = ("# f77port normalized assembly\n"
                "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n" + asm_text)
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran)
    res = verify.verify(asm, lib)
    assert res.ok, res.problems
    assert res.asm_guards == 2


@needs_toolchain
def test_save_without_restore_is_a_problem(tmp_path, fixtures_dir):
    """A save with no restore leaves the caller's rounding mode changed."""
    asm_text = (fixtures_dir / "sample.x86.s").read_text()
    asm_text = "# f77port normalized assembly\n\tstmxcsr\t-16(%rbp)\n" + asm_text
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran)
    res = verify.verify(asm, lib)
    assert any("no restore" in p for p in res.problems)


def test_render_says_match_or_mismatch(tmp_path):
    res = verify.VerifyResult(asm=tmp_path / "t.s", lib=tmp_path / "libt.a")
    assert "MISMATCH" in verify.render(res)
    res.asm_saves = 1
    res.asm_restores = 1
    res.members = [verify.Member(name="t.o", saves=1, restores=1)]
    assert "MATCH" in verify.render(res)


def test_missing_ar_is_an_error(tmp_path, monkeypatch):
    asm = tmp_path / "t.s"
    asm.write_text("\tnop\n")
    lib = tmp_path / "libt.a"
    lib.write_bytes(b"!<arch>\n")
    monkeypatch.setattr(verify.shutil, "which", lambda _n: None)
    with pytest.raises(verify.VerifyError, match="ar not found"):
        verify.verify(asm, lib)


def test_missing_objdump_is_an_error(tmp_path, monkeypatch):
    asm = tmp_path / "t.s"
    asm.write_text("\tnop\n")
    # A real archive, so extraction succeeds and the objdump lookup is what
    # fails -- otherwise the "cannot extract" path fires first and hides it.
    obj = tmp_path / "t.o"
    obj.write_bytes(b"\x90")
    lib = tmp_path / "libt.a"
    import subprocess
    subprocess.run(["ar", "rcs", str(lib), str(obj)], check=True)
    real = verify.shutil.which
    monkeypatch.setattr(verify.shutil, "which",
                        lambda n: None if n == "objdump" else real(n))
    with pytest.raises(verify.VerifyError, match="objdump not found"):
        verify.verify(asm, lib)


def test_unreadable_archive_is_an_error(tmp_path):
    asm = tmp_path / "t.s"
    asm.write_text("\tnop\n")
    lib = tmp_path / "libt.a"
    lib.write_bytes(b"not an archive at all\n")
    with pytest.raises(verify.VerifyError, match="cannot list"):
        verify.verify(asm, lib)


def test_empty_archive_is_an_error(tmp_path):
    asm = tmp_path / "t.s"
    asm.write_text("\tnop\n")
    lib = tmp_path / "libt.a"
    lib.write_bytes(b"!<arch>\n")
    with pytest.raises(verify.VerifyError, match="no members"):
        verify.verify(asm, lib)


def test_asm_without_header_is_noted(tmp_path):
    asm = tmp_path / "t.s"
    asm.write_text("\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n")
    lib = tmp_path / "libt.a"
    lib.write_bytes(b"!<arch>\n")
    with pytest.raises(verify.VerifyError):
        verify.verify(asm, lib)


@needs_toolchain
def test_asm_with_no_guard_has_nothing_to_verify(tmp_path, fixtures_dir):
    """An unguarded assembly cannot prove anything about the archive."""
    asm_text = (fixtures_dir / "sample.x86.s").read_text()
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran)
    res = verify.verify(asm, lib)
    assert not res.ok
    assert any("nothing to verify" in p for p in res.problems)


@needs_toolchain
def test_guard_count_difference_is_a_mismatch(tmp_path, fixtures_dir):
    """Two guards in the assembly, one in the archive: not the same code."""
    body = (fixtures_dir / "sample.x86.s").read_text()
    asm_text = ("# f77port normalized assembly\n"
                "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n"
                "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n"
                + body + "\n")
    # The archive is built from a *different* listing -- one guard, not two --
    # so the counts disagree without either side being guard-free.
    other = ("# f77port normalized assembly\n"
             "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n"
             + body + "\n")
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran, asm_override=other)
    res = verify.verify(asm, lib)
    assert not res.ok
    assert any("guard count differs" in p for p in res.problems)


@needs_toolchain
def test_stale_archive_is_noted(tmp_path, fixtures_dir):
    """An archive older than the assembly may not match it."""
    import os
    asm_text = (fixtures_dir / "sample.x86.s").read_text()
    asm_text = ("# f77port normalized assembly\n"
                "\tstmxcsr\t-16(%rbp)\n\tldmxcsr\t-16(%rbp)\n" + asm_text)
    fortran = (fixtures_dir / "trouble_sub.f").read_text()
    asm, lib = _archive(tmp_path, asm_text, fortran)
    # Make the archive look older than the assembly.
    os.utime(lib, (asm.stat().st_mtime - 60, asm.stat().st_mtime - 60))
    res = verify.verify(asm, lib)
    assert any("older than" in n for n in res.notes)


def test_render_shows_notes_and_problems(tmp_path):
    res = verify.VerifyResult(asm=tmp_path / "t.s", lib=tmp_path / "libt.a")
    res.notes.append("a note")
    res.problems.append("a problem")
    text = verify.render(res)
    assert "-- notes --" in text and "a note" in text
    assert "-- problems --" in text and "a problem" in text
