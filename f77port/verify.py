"""Check that a built archive actually contains the normalized assembly.

The port has one artifact that matters: the ``.a`` the linker sees. Everything
up to that point -- the comparison, the normalization, the ``.new.x86.s`` -- is
only a claim about what *should* be in the archive. This module checks the
claim against the bytes.

The discriminator is the MXCSR guard. Normalization inserts ``stmxcsr`` at
entry and ``ldmxcsr`` before every return; a plain gfortran compile of the same
Fortran emits neither. So a guard count in the archive that matches the
assembly, and is non-zero, means the object came from the assembly. A zero
count means it came from the Fortran -- which is what happens when the
``.new.x86.s`` is missing or stale and ``build-lib`` silently falls back.

That fallback is the failure this exists to catch. It is quiet by design: the
build succeeds, the archive links, and the only sign is a ``plain:`` line in
the build output that is easy to miss. A wrong answer with no diagnostic is
exactly what the guard was added to prevent, so it is worth a separate check
that reads the object rather than trusting the build log.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

PROG = "f77port"

#: The header normalization writes into every ``.new.x86.s``. Its presence is
#: how we know the assembly is the tool's output and not a hand-written or
#: compiler-emitted listing that happens to sit under the same name.
HEADER_MARK = "f77port normalized assembly"


class VerifyError(Exception):
    """A file could not be read, or a required tool is missing."""


@dataclass
class Member:
    """One object inside the archive, with its guard counts."""

    name: str
    saves: int = 0
    restores: int = 0

    @property
    def guards(self) -> int:
        return self.saves + self.restores


@dataclass
class VerifyResult:
    """Outcome of comparing an assembly listing against an archive."""

    asm: pathlib.Path
    lib: pathlib.Path
    asm_saves: int = 0
    asm_restores: int = 0
    members: list[Member] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def asm_guards(self) -> int:
        return self.asm_saves + self.asm_restores

    @property
    def ok(self) -> bool:
        # A match needs something to match. An assembly with no guard and an
        # archive with no guard agree on zero, which proves nothing -- the
        # plain build and the normalized build are indistinguishable at zero.
        # Requiring a non-zero count is what makes the comparison mean
        # something, so it is part of the verdict and not just a problem line.
        return (not self.problems
                and self.asm_guards > 0
                and any(m.guards == self.asm_guards for m in self.members))


def _count_guards(text: str) -> tuple[int, int]:
    """Count MXCSR saves and restores in a listing.

    Parsed rather than grepped so a mention in a comment or a symbol name does
    not count. The dialect is x86 on both sides: the assembly is normalized
    output and the archive is x86-64 by definition.
    """
    from . import asmparse

    saves = restores = 0
    for ln in asmparse.parse(text, asmparse.X86):
        if ln.kind is not asmparse.Kind.INSTR:
            continue
        if ln.mnemonic == "stmxcsr":
            saves += 1
        elif ln.mnemonic == "ldmxcsr":
            restores += 1
    return saves, restores


def _members(lib: pathlib.Path) -> list[str]:
    ar = shutil.which("ar")
    if ar is None:
        raise VerifyError("ar not found; cannot list the archive")
    proc = subprocess.run([ar, "t", str(lib)], capture_output=True, text=True)
    if proc.returncode != 0:
        raise VerifyError(f"cannot list {lib.name}:\n{proc.stderr}")
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def _disassemble(obj: pathlib.Path) -> str:
    objdump = shutil.which("objdump")
    if objdump is None:
        raise VerifyError("objdump not found; cannot read the object")
    proc = subprocess.run([objdump, "-d", str(obj)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise VerifyError(f"cannot disassemble {obj.name}:\n{proc.stderr}")
    return proc.stdout


def verify(asm: pathlib.Path | str, lib: pathlib.Path | str) -> VerifyResult:
    """Compare the guard signature of *asm* against every member of *lib*."""
    asm_path = pathlib.Path(asm)
    lib_path = pathlib.Path(lib)
    if not asm_path.is_file():
        raise VerifyError(f"no such assembly file: {asm_path}")
    if not lib_path.is_file():
        raise VerifyError(f"no such archive: {lib_path}")

    res = VerifyResult(asm=asm_path, lib=lib_path)

    asm_text = asm_path.read_text(errors="replace")
    if HEADER_MARK not in asm_text:
        res.notes.append(
            f"{asm_path.name} has no f77port header; it may not be normalized "
            f"output, so the guard comparison proves less than usual")
    res.asm_saves, res.asm_restores = _count_guards(asm_text)

    names = _members(lib_path)
    if not names:
        raise VerifyError(f"{lib_path.name} has no members")

    ar = shutil.which("ar")
    assert ar is not None  # _members already proved it exists
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run([ar, "x", str(lib_path.resolve())],
                              cwd=td, capture_output=True, text=True)
        if proc.returncode != 0:
            raise VerifyError(f"cannot extract {lib_path.name}:\n{proc.stderr}")
        for name in names:
            obj = pathlib.Path(td) / name
            if not obj.is_file():
                res.problems.append(f"{name}: listed in the archive but not "
                                    f"extracted")
                continue
            saves, restores = _count_guards(_disassemble(obj))
            res.members.append(Member(name=name, saves=saves,
                                      restores=restores))

    # --- the verdict ------------------------------------------------------
    #
    # A guard in the assembly that is absent from every member is the whole
    # point of the check: the archive was built from the Fortran. Say that,
    # rather than reporting a bare count difference the reader has to decode.
    if res.asm_guards == 0:
        res.problems.append(
            f"{asm_path.name} has no MXCSR guard, so there is nothing to "
            f"verify -- regenerate it with 'f77port improve' and check the "
            f"verdict before building")
        return res

    guarded = [m for m in res.members if m.guards > 0]
    if not guarded:
        res.problems.append(
            f"no member of {lib_path.name} has an MXCSR guard; the archive "
            f"was built from the Fortran, not from {asm_path.name}")
        return res

    matching = [m for m in guarded if m.guards == res.asm_guards]
    if not matching:
        worst = max(guarded, key=lambda m: m.guards)
        res.problems.append(
            f"guard count differs: {asm_path.name} has {res.asm_guards}, "
            f"{worst.name} has {worst.guards} -- the archive is not from this "
            f"assembly")
        return res

    # A save with no restore leaves the caller's rounding mode changed, which
    # is worse than no guard at all: the arithmetic silently differs for every
    # later call in the same thread.
    for m in res.members:
        if m.saves and not m.restores:
            res.problems.append(
                f"{m.name}: {m.saves} MXCSR save(s) but no restore -- the "
                f"caller's rounding mode is left changed")

    if lib_path.stat().st_mtime < asm_path.stat().st_mtime:
        res.notes.append(
            f"{lib_path.name} is older than {asm_path.name}; rebuild it to be "
            f"sure the archive matches")

    return res


def render(res: VerifyResult) -> str:
    """Short report: the two counts, then the verdict."""
    out: list[str] = []
    out.append(f"verify: {res.asm.name} vs {res.lib.name}")
    out.append(f"  asm     : {res.asm_guards} guard(s) "
               f"({res.asm_saves} save, {res.asm_restores} restore)")
    for m in res.members:
        out.append(f"  {m.name:<20} {m.guards} guard(s) "
                   f"({m.saves} save, {m.restores} restore)")
    out.append("")

    if res.notes:
        out.append("-- notes --")
        for n in res.notes:
            out.append(f"  * {n}")
        out.append("")

    if res.problems:
        out.append("-- problems --")
        for p in res.problems:
            out.append(f"  ! {p}")
        out.append("")

    if res.ok:
        out.append("VERDICT: MATCH")
        out.append("  the archive contains the guard this assembly inserts, so "
                   "the")
        out.append("  object came from the normalized listing, not the "
                   "Fortran.")
    else:
        out.append("VERDICT: MISMATCH")
        out.append("  do not ship this archive -- it is not the code that was "
                   "checked.")
    return "\n".join(out)
