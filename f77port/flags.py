"""Translate a Sun WorkShop f77 flag list into the closest gfortran flag set.

The translation is deliberately conservative: the default output is the *audit*
flag set, which reproduces the SPARC reference rounding behaviour rather than
maximising performance.  Every Sun flag that cannot be reproduced is reported in
``warnings`` so the caller can decide what to do.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Flags that are semantically irrelevant to numerics (accepted and dropped).
IGNORED = {
    "-g", "-g0", "-v", "-w", "-w0", "-#", "-dryrun", "-c", "-S",
}

#: Flags carrying an argument that we simply pass through / drop.
PASSTHROUGH_ARG = {
    "-I", "-L", "-l", "-D", "-U", "-R", "-o",
}

#: SPARC code-generation selectors.  They take ``=value`` on the command line
#: (``-xarch=v9``), so they must be matched on the part before ``=``; matching
#: whole tokens silently misses every real invocation.
ARCH_FLAGS = {
    "-xarch", "-xtarget", "-xchip", "-xcache", "-xregs", "-xtune",
}

#: The SPARC ISA the reference was compiled for, as named by ``-xarch=``.
#: Solaris 9 on UltraSPARC v9 is normally built with ``-xarch=v9``; without it
#: ``f77`` emits 32-bit code regardless of the hardware.
ARCH_MODES = {
    "v8": "v8",
    "v8plus": "v8plus",
    "v8plusa": "v8plus",
    "v8plusb": "v8plus",
    "v9": "v9",
    "v9a": "v9",
    "v9b": "v9",
}

#: Sun/Sun Studio runtime libraries with no Linux counterpart.
SUN_LIBS = {
    "-lF77", "-lU77", "-lsunmath", "-lsunimath", "-lsunperf", "-lmvec",
    "-lsocket", "-lnsl", "-lgen", "-lfast", "-lmalloc",
    # Sun Studio 10+ links these by default; there is no glibc equivalent.
    "-lfsu", "-lfui", "-lmopt", "-lsunperf_hpc",
}

#: The baseline audit flag set (numerics-first, matches SPARC -g -O).
AUDIT_FLAGS = [
    "-O1",
    "-g",
    "-ffp-contract=off",
    "-fno-fast-math",
    "-fno-tree-vectorize",
    "-mfpmath=sse",
    "-march=x86-64",
    "-std=legacy",
    "-fno-automatic",
    "-finit-local-zero",
    "-ffixed-line-length-none",
    "-frecord-marker=4",
    # Keep %rbp as a frame pointer. This is about the *guard*, not the code:
    # the MXCSR save/restore slots must be addressed from a register that the
    # compiler does not move. Leaf functions without a frame pointer address
    # their arguments and spills relative to %rsp, so reserving guard space
    # would shift every one of those offsets. Costs one register and the
    # prologue `push`; the floating-point instruction mix is unchanged
    # (verified: identical addss/subss/mulss/divss/andps/comiss counts with
    # and without this flag).
    "-fno-omit-frame-pointer",
]

#: Optimisation-level mapping: Sun -O/-xO<n> -> gfortran -O<n>.
_OPT_LEVELS = {
    "-O0": "-O0",
    "-O": "-O1", "-O1": "-O1", "-O2": "-O2", "-O3": "-O3", "-O4": "-O3", "-O5": "-O3",
    "-xO1": "-O1", "-xO2": "-O2", "-xO3": "-O3",
    "-xO4": "-O3", "-xO5": "-O3",
}


@dataclass
class FlagTranslation:
    """Result of translating a Sun f77 flag list."""

    gfortran_flags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    #: Set when ``-xarch=`` named a SPARC ISA (e.g. ``v9`` from Solaris 9 on
    #: UltraSPARC).  ``None`` when the flag list said nothing about it.
    sparc_mode: str | None = None

    def render(self) -> str:
        return " ".join(self.gfortran_flags)


def translate(sun_flags: list[str], audit: bool = True) -> FlagTranslation:
    """Translate a list of Sun f77 flags to gfortran flags.

    Parameters
    ----------
    sun_flags:
        The flags originally passed to Sun ``f77`` (without the compiler name).
    audit:
        If True (default) emit the numerics-first audit flag set.  If False,
        attempt a closer performance mapping (``-O2 -march=native`` etc.).
    """
    res = FlagTranslation()
    flags: list[str] = []
    seen_opt = False
    chosen_opt = ""
    it = iter(sun_flags)
    for tok in it:
        # Split "--flag=value" forms.
        base, _, val = tok.partition("=")

        if tok in IGNORED:
            continue

        if tok in _OPT_LEVELS:
            # The Sun level must reach the output. It used to set a flag and
            # then be discarded, so `-O3` produced the audit default `-O1`
            # with no warning -- a silent optimisation downgrade in a tool
            # whose whole job is to be exact about build settings.
            seen_opt = True
            chosen_opt = _OPT_LEVELS[tok]
            continue  # applied below

        # --- explicit numeric mappings -------------------------------------
        if base in ("-r8",) or tok == "-xtypemap=real:64":
            flags.append("-fdefault-real-8")
            res.warnings.append(
                "-r8/-xtypemap=real:64: '-fdefault-real-8' changes ALL default REAL "
                "to 8 bytes; verify no code depends on 4-byte REAL")
            continue
        if base in ("-i8",) or tok == "-xtypemap=integer:64":
            flags.append("-fdefault-integer-8")
            res.warnings.append(
                "-i8: '-fdefault-integer-8' changes ALL default INTEGER to 8 bytes")
            continue
        if tok == "-dbl" or tok == "-xtypemap=real:64,double:64":
            flags.extend(["-fdefault-real-8", "-fdefault-double-8"])
            continue

        if tok in ("-C",):
            flags.append("-fcheck=all")
            continue
        if tok == "-fnonstd" or base == "-ftrap":
            flags.append("-ffpe-trap=invalid,zero,overflow")
            continue
        if tok in ("-pic", "-PIC", "-KPIC", "-Kpic"):
            flags.append("-fPIC")
            continue
        if tok == "-openmp" or tok == "-xopenmp":
            flags.append("-fopenmp")
            continue
        if tok in ("-static", "-save", "-automatic"):
            # Sun defaults to static locals; -fno-automatic in AUDIT matches.
            continue
        if tok == "-free" or tok == "-freeform":
            flags.append("-ffree-form")
            continue
        if tok == "-u":
            flags.append("-fimplicit-none")
            continue
        if tok in ("-p", "-pthread", "-mt"):
            flags.append("-pthread")
            continue

        # --- known-unreproducible construct warnings -----------------------
        if tok in ("-fast",):
            res.warnings.append(
                "-fast implies non-IEEE (reassociation, fast-math); SPARC reference "
                "did NOT use it -> we do not emit -ffast-math")
            continue
        if tok in ("-xlibmil", "-xlibmieee", "-fns", "-misalign", "-dalign",
                   "-xvector", "-xipo", "-xia", "-xinterval"):
            res.warnings.append(f"{tok}: no gfortran equivalent; ignored (SPARC-only)")
            continue
        # SPARC ISA / machine selectors: these take "=value", so match on base.
        # -xarch=v9 is what makes Solaris 9 emit 64-bit UltraSPARC code; it is
        # the only trustworthy statement of the reference's word size.
        if base in ARCH_FLAGS:
            if base == "-xarch" and val:
                mode = ARCH_MODES.get(val.lower())
                if mode is not None:
                    res.sparc_mode = mode
                    res.warnings.append(
                        f"{base}={val}: SPARC ISA selector; dropped "
                        f"(recorded sparc_mode={mode})")
                else:
                    res.warnings.append(
                        f"{base}={val}: unknown SPARC ISA; dropped "
                        f"(set sparc_mode yourself)")
            elif val:
                res.warnings.append(
                    f"{base}={val}: SPARC machine selector; dropped (no x86 "
                    f"equivalent)")
            else:
                res.warnings.append(
                    f"{base}: SPARC machine selector; dropped (no x86 equivalent)")
            continue
        if base == "-xprofile":
            res.warnings.append(
                f"{base}{'=' + val if val else ''}: Sun PGO profiles; dropped "
                f"(use -fprofile-generate/-fprofile-use)")
            continue
        if tok.startswith("-xcheck"):
            flags.append("-fcheck=all")
            continue
        if tok == "-libmil":
            continue

        # preprocessor / include / library passthrough
        if base in PASSTHROUGH_ARG:
            flags.append(tok)
            continue
        if tok.startswith("-I") or tok.startswith("-D") or tok.startswith("-U"):
            flags.append(tok)
            continue
        if tok.startswith("-l") or tok.startswith("-L"):
            if tok in SUN_LIBS:
                res.warnings.append(
                    f"{tok}: Sun-only library; dropped (see docs/MANUAL.md §5.2)")
                continue
            flags.append(tok)
            continue

        if tok.startswith("-"):
            # An unsupported flag is an error, not a warning. Dropping it
            # quietly produced a build that differed from the SPARC reference
            # in a way the tool then reported as a numerics problem -- the
            # wrong diagnosis, and one the user could not act on. Refusing
            # here means the flag list is either translated or rejected, and
            # the caller never gets an object built from flags it did not ask
            # for.
            res.errors.append(
                f"unsupported flag {tok!r}: no gfortran equivalent "
                f"(add a mapping in f77port/flags.py)")
            continue
        # bare token: treat as a linker object / library name, pass through
        flags.append(tok)

    # --- assemble final list ----------------------------------------------
    if audit:
        out = list(AUDIT_FLAGS)
        # user supplied optimisation overrides the audit default
        if seen_opt:
            out = [f for f in out if not f.startswith("-O")]
            out.insert(0, chosen_opt)
        # de-duplicate while preserving order
        seen: set[str] = set()
        dedup = []
        for f in flags:
            if f in seen:
                continue
            seen.add(f)
            dedup.append(f)
        # user flags that duplicate audit defaults are harmless; append extras
        for f in dedup:
            if f not in out:
                out.append(f)
        res.gfortran_flags = out
    else:
        out = [chosen_opt or "-O2", "-march=native", "-g", "-std=legacy",
               "-fno-automatic", "-finit-local-zero", "-ffixed-line-length-none"]
        out.extend(flags)
        res.gfortran_flags = out

    if not sun_flags:
        res.warnings.append("empty flag list; using audit defaults")

    return res