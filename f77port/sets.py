"""Set-based analysis: work on a matched family of SPARC and x86 files.

A "set" is a group of files sharing a base name and a fixed suffix pattern::

    <name>.sparc.f     Fortran source as built on Solaris 9 (optional)
    <name>.sparc.F     preprocessed Fortran source (optional)
    <name>.sparc.s     SPARC assembly, disassembled from the Sun f77 .o
                       (REQUIRED; see the recipe in analyze() below)
    <name>.x86.f       Fortran source for the x86 build (optional)
    <name>.x86.F       preprocessed Fortran source (optional)
    <name>.f           the same source under its plain name (optional)
    <name>.x86.s       x86-64 assembly (generated if absent)

``<name>.f`` is what a real archive directory has: the Makefile compiles the
plain name, and the ``.x86.`` infix only exists in test fixtures. It is used as
the x86 source when ``<name>.x86.f`` is absent, so ``--rebuild-x86`` works on a
directory that was never renamed to the set convention.

Analysis compares ``<name>.sparc.s`` against the x86 listing, and writes the
improved version to one name, which is also the one ``build-lib`` consumes::

    <name>.new.x86.s   normalized assembly (always written on success)
    <name>.new.x86.o   assembled object (with --compile)

One name for one artifact. There used to be two -- this one and a copy under a
second suffix -- which meant two files that could drift apart, with the linker
reading whichever it happened to find. Inputs are still never overwritten: no
input carries the suffix.

The SPARC assembly cannot be synthesised here -- there is no SPARC compiler on the
target -- so a missing ``<name>.sparc.s`` is a hard error that names the command to
run on the Solaris 9 box.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from dataclasses import dataclass, field

from . import asmparse, detect

from . import compare, normalize as norm_mod, flags as flags_mod

#: suffix -> kind
SOURCE_EXTS = ("f", "F")
ASM_EXT = "s"
SIDES = ("sparc", "x86")
NEW_TAG = "new.x86"


class SetError(RuntimeError):
    """A problem that prevents analysis of the set."""


@dataclass
class SetFiles:
    """Located files for one set."""

    name: str
    directory: pathlib.Path
    found: dict[str, pathlib.Path] = field(default_factory=dict)

    # convenience accessors -------------------------------------------------

    def _get(self, side: str, ext: str) -> pathlib.Path | None:
        return self.found.get(f"{side}.{ext}")

    @property
    def sparc_source(self) -> pathlib.Path | None:
        return self._get("sparc", "f") or self._get("sparc", "F")

    @property
    def sparc_asm(self) -> pathlib.Path | None:
        return self._get("sparc", "s")

    @property
    def x86_source(self) -> pathlib.Path | None:
        return self._get("x86", "f") or self._get("x86", "F")

    @property
    def x86_asm(self) -> pathlib.Path | None:
        return self._get("x86", "s")

    # output paths ---------------------------------------------------------

    def out(self, ext: str) -> pathlib.Path:
        """``<name>.new.x86.<ext>`` in the set directory.

        Written once, and read straight back by build-lib. Keeping a second
        copy under another name would mean two files that can disagree.
        """
        return self.directory / f"{self.name}.{NEW_TAG}.{ext}"

    def describe(self) -> str:
        lines = [f"set {self.name!r} in {self.directory}"]
        for key in sorted(self.found):
            lines.append(f"  {key:<14} {self.found[key].name}")
        for key in ("sparc.f", "sparc.F", "sparc.s", "x86.f", "x86.F", "x86.s"):
            if key not in self.found:
                lines.append(f"  {key:<14} (absent)")
        return "\n".join(lines)


def discover(directory: pathlib.Path | str, name: str) -> SetFiles:
    """Find every ``<name>.<side>.<ext>`` file that exists in *directory*."""
    d = pathlib.Path(directory)
    if not d.is_absolute():
        d = d.resolve()
    if not d.is_dir():
        raise SetError(f"not a directory: {d}")

    found: dict[str, pathlib.Path] = {}
    for side in SIDES:
        for ext in (*SOURCE_EXTS, ASM_EXT):
            p = d / f"{name}.{side}.{ext}"
            if p.is_file():
                found[f"{side}.{ext}"] = p

    # A plain NAME.f is the x86 source too. The set convention is
    # NAME.x86.f, but a real project's Makefile compiles NAME.f -- that is the
    # file the user actually has, and requiring a rename to use --rebuild-x86
    # meant the flag silently had nothing to build from. Only used when
    # NAME.x86.f is absent, so the explicit name still wins.
    if "x86.f" not in found and "x86.F" not in found:
        for ext in SOURCE_EXTS:
            p = d / f"{name}.{ext}"
            if p.is_file():
                found[f"x86.{ext}"] = p
                break

    if not found:
        # give a useful hint about what we looked for
        want = ", ".join(f"{name}.{s}.{e}" for s in SIDES
                         for e in (*SOURCE_EXTS, ASM_EXT))
        raise SetError(f"no files for set {name!r} in {d}\n  looked for: {want}")

    return SetFiles(name=name, directory=d, found=found)


def discover_all(directory: pathlib.Path | str) -> list[SetFiles]:
    """Find every set in *directory*, one per Fortran source stem.

    A real archive directory has many routines, not one, and the Makefile
    compiles all of them. Requiring the user to name each one meant the
    directory-wide case -- the common case -- was a shell loop they had to
    write themselves, and a routine they forgot was a routine that silently
    kept the plain build.

    The stem is taken from the source, so ``NAME.f`` and ``NAME.sparc.f`` both
    resolve to the set ``NAME``. A stem with no SPARC reference is still
    returned: ``analyze`` reports the missing reference, which is more useful
    than the file being invisible.
    """
    d = pathlib.Path(directory)
    if not d.is_absolute():
        d = d.resolve()
    if not d.is_dir():
        raise SetError(f"not a directory: {d}")

    stems: list[str] = []
    for p in sorted(d.iterdir()):
        # p.suffix carries the dot, so compare against ".f" not "f".
        if not p.is_file() or p.suffix not in (".f", ".F", ".f77", ".for"):
            continue
        # A generated probe driver is not a library source: it contains a
        # PROGRAM, so compiling it into the archive is a duplicate main. It
        # must be excluded before the suffix strip, or "alpha.numprobe.f"
        # becomes the stem "alpha.numprobe" and gets analysed as a routine.
        if p.name.endswith((".numprobe.f", ".numprobe.F")):
            continue
        stem = p.name
        for suffix in (".sparc.f", ".sparc.F", ".x86.f", ".x86.F",
                       ".f", ".F", ".f77", ".for"):
            if stem.endswith(suffix):
                stem = stem[:-len(suffix)]
                break
        if stem and stem not in stems:
            stems.append(stem)

    if not stems:
        raise SetError(f"no Fortran sources in {d}")

    out: list[SetFiles] = []
    for stem in stems:
        try:
            out.append(discover(d, stem))
        except SetError:
            # A stem whose only file is, say, NAME.f77 has no set convention
            # match. Skip it rather than failing the whole directory: the
            # others are still worth analysing.
            continue
    if not out:
        raise SetError(f"no analysable sets in {d}")
    return out


@dataclass
class AnalysisResult:
    files: SetFiles
    report: compare.Report | None = None
    x86_asm: pathlib.Path | None = None
    generated_x86: bool = False
    new_asm: pathlib.Path | None = None
    new_obj: pathlib.Path | None = None
    normalize_result: norm_mod.NormalizeResult | None = None
    verdict: str = "unknown"
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    diffs: dict[str, tuple[int, int]] = field(default_factory=dict)
    #: Instruction lines normalization rewrote, and how many there were before.
    #: ``changed_lines / max(before_lines, 1)`` is the change fraction. The
    #: ratio and leak checks say whether the result is right; this says whether
    #: the tool had to touch the file to get there. A routine that already had
    #: the guard and no FMA reports 0 and a PASS, which is a different fact
    #: from one that needed 40% of its instructions rewritten to reach the same
    #: PASS.
    changed_lines: int = 0
    before_lines: int = 0
    #: Other files in the directory that parse as real listings. Non-empty only
    #: when the supplied reference was not assembly, and it is the difference
    #: between "your file is wrong, fix it" and "the listing is sitting right
    #: there under the compiler's default name".
    candidate_listings: list[str] = field(default_factory=list)
    #: True when normalization wanted to insert an MXCSR guard and could not.
    #:
    #: The guard is what stops a caller that has FTZ/DAZ set from flushing a
    #: subnormal result to zero -- a wrong answer with no diagnostic. When the
    #: compiler omitted the frame pointer there is nowhere safe to put it, so
    #: normalization declines and says why in a note. That note used to be
    #: dropped: the report said PASS and the object shipped without the guard.
    guard_missing: bool = False
    #: True when no x86 listing was supplied and no compiler could be found to
    #: make one. That is a distinct failure from "the SPARC file is a log" and
    #: the two get confused when only the verdict is visible.
    no_compiler: bool = False

    @property
    def ok(self) -> bool:
        return self.verdict == "PASS"


def _compile_to_asm(source: pathlib.Path, out: pathlib.Path,
                    compiler: str, gfortran_flags: list[str],
                    extra: list[str]) -> None:
    exe = shutil.which(compiler)
    if exe is None:
        raise SetError(f"compiler not found: {compiler}")
    cmd = [exe, *extra, *gfortran_flags, "-S", str(source), "-o", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SetError(f"compiling {source.name} failed:\n{proc.stderr}")
    if not out.is_file():
        raise SetError(f"compiler produced no output for {source.name}")


def _assemble(asm: pathlib.Path, obj: pathlib.Path) -> None:
    exe = shutil.which("gcc")
    if exe is None:
        raise SetError("gcc not found; cannot assemble the normalized output")
    proc = subprocess.run([exe, "-c", "-g", str(asm), "-o", str(obj)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise SetError(f"assembling {asm.name} failed:\n{proc.stderr}")


def _count_classes(text: str, dialect: str) -> dict[str, int]:
    from . import asmparse
    from .opclass import classify
    counts: dict[str, int] = {}
    for ln in asmparse.parse(text, dialect):
        if ln.kind is not asmparse.Kind.INSTR:
            continue
        cls = classify(dialect, ln.mnemonic, ln.operands)
        counts[cls.value] = counts.get(cls.value, 0) + 1
    return counts


def _verdict(report: compare.Report) -> tuple[str, list[str], list[str]]:
    """Return (verdict, notes, problems) from a comparison report."""
    problems: list[str] = []
    notes: list[str] = []

    # Checked first: with no FP ops on either side every other check passes
    # vacuously, so a wrong file, a truncated listing or a non-SPARC dump would
    # be reported as a confident PASS on nothing at all.
    if report.empty:
        problems.append(
            "no floating-point operations found in either listing -- is this "
            "really a SPARC object listing plus its x86 counterpart?")

    if not report.leaks.clean:
        for k, v in report.leaks.leaks.items():
            problems.append(f"variance op present on x86: {k} x{v}")

    # Class-share findings are reported, never failed. They compare two
    # optimisers' choices, and two compilers may emit entirely different
    # sequences for arithmetic that is bit-identical. Measured on the target
    # machine: loopdev=0.502 with a numeric match on all 18 probe cases.
    if not report.ratios.ok:
        if report.ratios.only_in_sparc:
            notes.append("FP classes only on SPARC side (informational): "
                         + ", ".join(report.ratios.only_in_sparc))
        if report.ratios.only_in_x86:
            notes.append("FP classes only on x86 side (informational): "
                         + ", ".join(report.ratios.only_in_x86))
        if report.ratios.worst_deviation > 0.25:
            worst = max(report.ratios.deviations.items(), key=lambda kv: kv[1])
            notes.append(f"class {worst[0]} share differs by {worst[1]:.3f} "
                         f"(optimiser choice, not a defect on its own)")

    if report.loop_verdict_fails:
        lr = report.loop_ratios
        worst = max(lr.deviations.items(), key=lambda kv: kv[1])
        notes.append(
            f"loop-body mix differs: {worst[0]} share by {worst[1]:.3f} "
            f"inside the loop (likely reassociation or a different unroll; "
            f"confirm with 'f77port numeric')")

    if report.sparc_loop is None:
        notes.append("no loop body found in the SPARC listing "
                     "(straight-line code; whole-file ratios used)")
    if report.x86_loop is None and report.sparc_loop is not None:
        notes.append("no loop body found in the x86 listing "
                     "(compiler may have fully unrolled the loop)")

    if problems:
        return "FAIL", notes, problems
    return "PASS", notes, problems


HEADER = """\
# f77port normalized assembly -- do not hand-edit blindly
#   source set : {name}
#   reference  : {sparc}
#   derived from: {origin}
# Reproduces SPARC binary64 rounding: FMA split into mul+add, MXCSR forced to
# round-to-nearest with FTZ/DAZ clear (restored on return). Generated by
# 'f77port analyze'.
"""


def _dialect_of(lines) -> str:
    """Guess the dialect of a listing from its register names.

    Thin wrapper over :func:`f77port.detect.dialect_of`, kept because the set
    pipeline is the main consumer and tests reach for it here.
    """
    return detect.dialect_of(lines)


def _candidate_listings(directory: pathlib.Path,
                        exclude: pathlib.Path | None = None
                        ) -> list[pathlib.Path]:
    """Files in ``directory`` that look like real *SPARC* listings.

    The obvious test -- "parses without errors and yields instructions" -- is
    useless here: the x86 listing parses as SPARC too, because every x86
    mnemonic the classifier does not recognise becomes a synthetic INT entry.
    That is how a directory with one SPARC listing, one x86 listing and one log
    came back as "nearby=3". The dialect is decided by register names, which
    cannot be confused.
    """
    out: list[pathlib.Path] = []
    for p in sorted(directory.iterdir()):
        if not p.is_file() or (exclude is not None and p == exclude):
            continue
        if p.suffix not in (".s", ".S", ".asm", ".txt"):
            continue
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        if not text.strip():
            continue
        lines = asmparse.parse(text, asmparse.SPARC)
        if detect.looks_like_build_log(lines):
            continue
        if not any(ln.kind is asmparse.Kind.INSTR for ln in lines):
            continue
        if detect.dialect_of(lines) == "sparc":
            out.append(p)
    return out


@dataclass
class _AnalysisContext:
    """Everything the analysis steps need, and everything they accumulate.

    One object flows through the pipeline instead of a dozen local variables
    threaded between numbered comment blocks. A new step is a new function that
    takes and returns this context; the orchestrator never changes.
    """

    files: SetFiles
    compiler: str
    sun_flags: list[str]
    extra: list[str]
    rebuild_x86: bool
    level: str
    compile_object: bool
    write: bool
    result: AnalysisResult


def _step_require_sparc_reference(ctx: _AnalysisContext) -> None:
    """Step 1: the SPARC reference is mandatory and cannot be generated here."""
    files = ctx.result.files
    name = ctx.files.name
    if files.sparc_asm is None:
        raise SetError(
            f"missing {name}.sparc.s in {files.directory}\n"
            f"  The SPARC assembly is the reference and cannot be generated on "
            f"this machine.\n"
            f"  On the Solaris 9 box run:\n"
            f"    f77 -g -O -KPIC -DSYSV -c {name}.f -o {name}.o\n"
            f"    dis {name}.o > {name}.sparc.s\n"
            f"  Sun f77 has no -S (it rejects it), and Solaris has no objdump,\n"
            f"  so the listing is disassembled from the object with dis.  Use the\n"
            f"  production flags exactly: with no -xarch, f77 emits 32-bit SPARC,\n"
            f"  and that word size must match your build.")


def _step_obtain_x86_listing(ctx: _AnalysisContext) -> None:
    """Step 2: use the existing x86 listing, or compile one.

    An existing NAME.x86.s is an *input* and is reused as-is. That is the
    right default -- a hand-written or previously verified listing must not
    be silently replaced -- but it means a flag change has no effect until
    the listing is regenerated. `--rebuild-x86` forces that, and it is the
    only way `--sun` and `--extra` can reach the x86 side at all.
    """
    res = ctx.result
    files = res.files
    name = files.name
    x86_asm = files.x86_asm
    if x86_asm is not None and ctx.rebuild_x86:
        if files.x86_source is None:
            raise SetError(
                f"cannot rebuild {x86_asm.name}: no {name}.x86.f/.F in "
                f"{files.directory}\n"
                f"  --rebuild-x86 regenerates the listing from Fortran source. "
                f"Without a source there is nothing to rebuild from, and the "
                f"existing listing is the only copy -- drop the flag to use "
                f"it as-is.")
        x86_asm = None
    if x86_asm is None:
        if files.x86_source is None:
            raise SetError(
                f"missing both {name}.x86.s and {name}.x86.f/.F in "
                f"{files.directory}\n"
                f"  Provide the x86 assembly, or the Fortran source so it can be "
                f"compiled here.")
        tr = flags_mod.translate(ctx.sun_flags or
                                 ["-g", "-O", "-KPIC", "-DSYSV"])
        # An unsupported flag is fatal here, not a note. Compiling anyway would
        # build the x86 side from a flag list the SPARC reference never saw,
        # and the resulting difference would surface as a numerics problem --
        # a diagnosis pointing at the arithmetic when the cause is the flags.
        if tr.errors:
            res.verdict = "FAIL"
            res.problems.extend(tr.errors)
            raise _Stop()
        x86_asm = files.directory / f"{name}.x86.s"
        _compile_to_asm(files.x86_source, x86_asm, ctx.compiler,
                        tr.gfortran_flags, ctx.extra)
        res.generated_x86 = True
        res.notes.append(f"generated {x86_asm.name} from {files.x86_source.name}")
    res.x86_asm = x86_asm


def _step_compare(ctx: _AnalysisContext) -> None:
    """Step 3: compare the two listings and record the verdict."""
    res = ctx.result
    files = res.files
    name = files.name
    sparc_text = files.sparc_asm.read_text(errors="replace")
    x86_text = res.x86_asm.read_text(errors="replace")
    report = compare.build_report(sparc_text, x86_text)
    res.report = report
    verdict, notes, problems = _verdict(report)
    res.verdict = verdict
    res.notes.extend(notes)
    res.problems.extend(problems)

    # When the SPARC side is not a listing, say so and point at anything nearby
    # that *is* one. The filename is a convention, not a guarantee: on the
    # target machine the reference is often sitting under the name the compiler
    # chose (trouble_sub.s) or the wrapper captured a log under the expected
    # name. Looking for real assembly by content is more useful than repeating
    # the convention the user already followed.
    bad = report.build_log or report.wrong_lang or report.binary
    if bad == "sparc":
        cands = _candidate_listings(files.directory, exclude=files.sparc_asm)
        res.candidate_listings = [p.name for p in cands]
        if cands:
            res.problems.append(
                f"{files.sparc_asm.name} is not assembly; these nearby "
                f"files look like real listings: "
                + ", ".join(p.name for p in cands)
                + f"  (rename one to {files.sparc_asm.name}, or pass it as "
                  f"the reference)")
        else:
            res.problems.append(
                f"{files.sparc_asm.name} is not assembly and no other "
                f"listing was found in {files.directory} -- regenerate it "
                f"on the Solaris machine with "
                f"'f77 -g -O -KPIC -DSYSV -c {name}.f -o {name}.o' then "
                f"'dis {name}.o > {name}.sparc.s' and copy it here")


def _step_normalize(ctx: _AnalysisContext) -> None:
    """Step 4: normalize the x86 listing and measure what changed."""
    res = ctx.result
    x86_text = res.x86_asm.read_text(errors="replace")
    norm = norm_mod.normalize(x86_text,
                              expand_fmas=True,
                              add_guard=True,
                              shim_calls=False,
                              check=True,
                              level=ctx.level)
    res.normalize_result = norm

    if norm.unsupported:
        res.verdict = "FAIL"
        res.problems.append(f"cannot normalize: {norm.unsupported}")
        raise _Stop()
    if norm.verify is not None and not norm.verify.ok:
        res.verdict = "FAIL"
        res.problems.extend(norm.verify.problems)
        raise _Stop()

    # A guard that normalization declined to insert is not a cosmetic gap: it
    # is the difference between a subnormal result and a silent zero when the
    # caller has FTZ/DAZ set. Reporting PASS here would hand the caller an
    # object that looks verified and is missing a protection the tool meant to
    # add, so it is surfaced as a problem and it fails the verdict.
    gr = norm.guard
    if gr is not None and getattr(gr, "guards_inserted", 0) == 0:
        res.guard_missing = True
        res.problems.append(
            "MXCSR guard not inserted: the x86 listing has no frame pointer to "
            "anchor it, so normalization declined. Regenerate that listing "
            "with -fno-omit-frame-pointer added to your Fortran flags "
            "(the f77port audit set already includes it; a hand-written "
            "Makefile usually does not). Without the guard a caller that sets "
            "FTZ/DAZ makes x86 flush a subnormal result to zero where SPARC "
            "produces the subnormal -- a wrong answer with no diagnostic.")
        for note in getattr(gr, "notes", ()):
            res.problems.append(f"guard: {note}")
        res.verdict = "FAIL"
        raise _Stop()

    # instruction-class deltas between the original and the new listing
    before = _count_classes(x86_text, "x86")
    after = _count_classes(norm.text, "x86")
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key, 0), after.get(key, 0)
        if a != b:
            res.diffs[key] = (b, a)

    # How much of the listing normalization actually rewrote. The ratio and
    # leak checks say whether the *result* is right; this says whether the tool
    # had to touch the file to get there. A routine that already had the guard
    # and no FMA reports 0.0 and a PASS, which is a different fact from one
    # that needed 40% of its instructions rewritten to reach the same PASS.
    res.changed_lines, res.before_lines = compare.change_metric(
        asmparse.parse(x86_text, asmparse.X86),
        asmparse.parse(norm.text, asmparse.X86))


def _step_verdict_and_write(ctx: _AnalysisContext) -> None:
    """Step 5: decide the verdict, then write outputs only if it passes.

    The verdict is decided before anything is written. Computing it after the
    write meant a FAIL still produced a .new.x86.s and .new.x86.o: a
    valid-looking object that had never been checked, next to a non-zero exit
    code. Success is defined once on the Report so this cannot drift from
    what the CLI prints.
    """
    res = ctx.result
    files = res.files
    name = files.name
    norm = res.normalize_result
    res.verdict = "PASS" if res.report.ok else "FAIL"
    if res.verdict != "PASS":
        if res.report.empty:
            res.problems.append(
                "no floating-point operations found in either listing")
        for k, v in res.report.leaks.leaks.items():
            res.problems.append(f"variance op present on x86: {k} x{v}")
        if res.report.ratios.only_in_sparc:
            res.problems.append("FP classes only on SPARC side: "
                                + ", ".join(res.report.ratios.only_in_sparc))
        if res.report.ratios.only_in_x86:
            res.problems.append("FP classes only on x86 side: "
                                + ", ".join(res.report.ratios.only_in_x86))
        if res.report.ratios.worst_deviation > 0.25:
            worst = max(res.report.ratios.deviations.items(),
                        key=lambda kv: kv[1])
            res.problems.append(
                f"class {worst[0]} share differs by {worst[1]:.3f}")
        if res.report.loop_verdict_fails:
            lr = res.report.loop_ratios
            worst = max(lr.deviations.items(), key=lambda kv: kv[1])
            res.problems.append(
                f"the loop body differs: class {worst[0]} share differs by "
                f"{worst[1]:.3f} inside the loop, which the whole-file ratio "
                f"hides")
        return

    if ctx.write:
        header = HEADER.format(name=name,
                               sparc=files.sparc_asm.name,
                               origin=res.x86_asm.name)
        new_asm = files.out("s")
        new_asm.write_text(header + norm.text)
        res.new_asm = new_asm

        if ctx.compile_object:
            new_obj = files.out("o")
            _assemble(new_asm, new_obj)
            res.new_obj = new_obj


class _Stop(Exception):
    """Raised by a step that has already recorded a FAIL verdict.

    The pipeline stops here without writing anything. Using an exception keeps
    the early-return bookkeeping out of every step and makes "did we finish?"
    one question asked in one place.
    """


#: The analysis pipeline, in order. A new stage is a new entry here plus a
#: function above; nothing else changes.
PIPELINE = (
    _step_require_sparc_reference,
    _step_obtain_x86_listing,
    _step_compare,
    _step_normalize,
    _step_verdict_and_write,
)


def analyze(directory: pathlib.Path | str,
            name: str,
            *,
            compiler: str = "gfortran",
            sun_flags: list[str] | None = None,
            extra_flags: list[str] | None = None,
            compile_object: bool = False,
            rebuild_x86: bool = False,
            level: str = "safe",
            write: bool = True) -> AnalysisResult:
    """Locate, compare and normalize one set. Never destroys input files."""
    files = discover(directory, name)
    ctx = _AnalysisContext(
        files=files,
        compiler=compiler,
        sun_flags=list(sun_flags or []),
        extra=list(extra_flags or []),
        rebuild_x86=rebuild_x86,
        level=level,
        compile_object=compile_object,
        write=write,
        result=AnalysisResult(files=files),
    )
    for step in PIPELINE:
        try:
            step(ctx)
        except _Stop:
            break
    return ctx.result


def receipt(res: AnalysisResult) -> str:
    """One short line summarising the analysis, meant to be retyped by hand.

    The full render() is for a terminal you are sitting at. This is for relaying
    a result by voice or on another machine, so it is deliberately terse: name,
    verdict, leak classes, worst deviation with the class that caused it, totals,
    unroll factor and loop-body deviation.
    """
    rep = res.report
    if rep is None:
        return f"{res.files.name}: {res.verdict} (no comparison)"
    line = rep.receipt(res.files.name)
    if res.ok and res.new_asm is not None:
        line += f" out={res.new_asm.name}"
    return line


def render(res: AnalysisResult) -> str:
    """Human-readable report for one set."""
    out: list[str] = []
    out.append("=" * 72)
    out.append(f"f77port analyze -- set {res.files.name!r}")
    out.append("=" * 72)
    out.append("")
    out.append(res.files.describe())
    out.append("")

    if res.report is not None:
        out.append(res.report.render())
        out.append("")

    if res.diffs:
        out.append("-- instruction-class changes in the new assembly --")
        for key, (before, after) in res.diffs.items():
            arrow = "->" if after < before else "->"
            out.append(f"  {key:<15} {before:>5} {arrow} {after:<5}")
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

    if res.new_asm is not None:
        out.append("-- output --")
        out.append(f"  {res.new_asm}")
        if res.new_obj is not None:
            out.append(f"  {res.new_obj}")
        out.append("")

    out.append(f"VERDICT: {res.verdict}")
    if res.ok:
        out.append("  operation mix matches the SPARC reference and the "
                   "normalized")
        out.append("  assembly passed verification. + - * / SQRT agree to the "
                   "bit;")
        out.append("  transcendental (libm) calls may differ by a few ulp.")
    else:
        out.append("  do not splice the object yet -- the problems above are "
                   "not")
        out.append("  rounding noise: the two builds are not doing the same "
                   "work.")
    return "\n".join(out)