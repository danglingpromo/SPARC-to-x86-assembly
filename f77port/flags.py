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


@dataclass(frozen=True)
class _Rule:
    """One declarative translation rule.

    A rule either *maps* (emits gfortran flags), *warns* (records a note and
    drops), or *errors* (records a problem and drops). Matching order is the
    order of :data:`RULES`; the first rule whose predicate accepts the token
    wins. Adding support for a new Sun flag is one entry here -- no control
    flow to thread through a hundred-line if/elif chain.
    """

    name: str
    match: object  # callable(token, base, val) -> bool
    emit: tuple[str, ...] = ()
    warn: str = ""
    error: str = ""
    #: Set for rules that record the SPARC ISA instead of dropping it.
    isa: bool = False


def _exact(*toks: str):
    toks = frozenset(toks)
    return lambda tok, base, val: tok in toks


def _base_is(*bases: str):
    bases = frozenset(bases)
    return lambda tok, base, val: base in bases


def _base_eq_base(base: str, val: str):
    return lambda tok, base, val: base == base and val == val


def _prefix(*prefixes: str):
    return lambda tok, base, val: tok.startswith(prefixes)


def _in_sun_libs(tok: str, base: str, val: str) -> bool:
    return tok in SUN_LIBS


#: Declarative rule table, evaluated in order. Exact-token and base-match
#: rules come first so that e.g. ``-xarch=v9`` is handled by the ISA rule
#: rather than falling through to the generic "unsupported" error.
RULES: tuple[_Rule, ...] = (
    # -- numeric type mappings ------------------------------------------------
    _Rule("-r8 / -xtypemap=real:64",
          lambda t, b, v: b == "-r8" or t == "-xtypemap=real:64",
          emit=("-fdefault-real-8",),
          warn="-r8/-xtypemap=real:64: '-fdefault-real-8' changes ALL default "
               "REAL to 8 bytes; verify no code depends on 4-byte REAL"),
    _Rule("-i8 / -xtypemap=integer:64",
          lambda t, b, v: b == "-i8" or t == "-xtypemap=integer:64",
          emit=("-fdefault-integer-8",),
          warn="-i8: '-fdefault-integer-8' changes ALL default INTEGER to "
               "8 bytes"),
    _Rule("-dbl / -xtypemap=real:64,double:64",
          _exact("-dbl", "-xtypemap=real:64,double:64"),
          emit=("-fdefault-real-8", "-fdefault-double-8")),

    # -- checks, traps, PIC, threading ----------------------------------------
    _Rule("-C", _exact("-C"), emit=("-fcheck=all",)),
    _Rule("-fnonstd / -ftrap",
          lambda t, b, v: t == "-fnonstd" or b == "-ftrap",
          emit=("-ffpe-trap=invalid,zero,overflow",)),
    _Rule("PIC", _exact("-pic", "-PIC", "-KPIC", "-Kpic"), emit=("-fPIC",)),
    _Rule("OpenMP", _exact("-openmp", "-xopenmp"), emit=("-fopenmp",)),
    _Rule("-free / -freeform", _exact("-free", "-freeform"),
          emit=("-ffree-form",)),
    _Rule("-u", _exact("-u"), emit=("-fimplicit-none",)),
    _Rule("threading", _exact("-p", "-pthread", "-mt"), emit=("-pthread",)),
    _Rule("-xcheck*", lambda t, b, v: t.startswith("-xcheck"),
          emit=("-fcheck=all",)),

    # -- dropped without complaint (Sun defaults or no-ops) -------------------
    _Rule("static locals", _exact("-static", "-save", "-automatic")),
    _Rule("-libmil", _exact("-libmil")),

    # -- known-unreproducible constructs: warn --------------------------------
    _Rule("-fast", _exact("-fast"),
          warn="-fast implies non-IEEE (reassociation, fast-math); SPARC "
               "reference did NOT use it -> we do not emit -ffast-math"),
    _Rule("SPARC-only optimisers",
          _exact("-xlibmil", "-xlibmieee", "-fns", "-misalign", "-dalign",
                 "-xvector", "-xipo", "-xia", "-xinterval"),
          warn="{tok}: no gfortran equivalent; ignored (SPARC-only)"),

    # -- SPARC ISA / machine selectors ----------------------------------------
    # These take "=value", so they match on the base. -xarch=v9 is what makes
    # Solaris 9 emit 64-bit UltraSPARC code; it is the only trustworthy
    # statement of the reference's word size.
    _Rule("-xarch", _base_is("-xarch"), warn="{base}={val}: SPARC ISA "
          "selector; dropped (recorded sparc_mode={mode})", isa=True),
    _Rule("other machine selectors",
          _base_is("-xtarget", "-xchip", "-xcache", "-xregs", "-xtune"),
          warn="{base}={val}: SPARC machine selector; dropped (no x86 "
               "equivalent)"),
    _Rule("-xprofile", _base_is("-xprofile"),
          warn="{base}{eqval}: Sun PGO profiles; dropped (use "
               "-fprofile-generate/-fprofile-use)"),

    # -- Sun-only runtime libraries (before the generic -l passthrough) -------
    _Rule("Sun-only libraries", _in_sun_libs,
          warn="{tok}: Sun-only library; dropped (see docs/MANUAL.md §5.2)"),

    # -- passthrough -----------------------------------------------------------
    _Rule("arg passthrough", _base_is("-I", "-L", "-l", "-D", "-U", "-R", "-o"),
          emit=("{tok}",)),
    _Rule("include/define prefix", _prefix("-I", "-D", "-U"), emit=("{tok}",)),
    _Rule("library prefix", _prefix("-l", "-L"), emit=("{tok}",)),
)


def _match_rule(tok: str, base: str, val: str) -> _Rule | None:
    """First rule in :data:`RULES` whose predicate accepts this token."""
    for rule in RULES:
        if rule.match(tok, base, val):  # type: ignore[operator]
            return rule
    return None


def _record_isa(res: FlagTranslation, base: str, val: str) -> None:
    """Handle an ``-xarch=`` token: record the ISA, warn, and drop it."""
    if val:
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
    else:
        res.warnings.append(
            f"{base}: SPARC machine selector; dropped (no x86 equivalent)")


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
    for tok in sun_flags:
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

        rule = _match_rule(tok, base, val)
        if rule is not None:
            for emit in rule.emit:
                flags.append(emit.format(tok=tok, base=base, val=val))
            if rule.isa:
                _record_isa(res, base, val)
                continue
            if rule.warn:
                res.warnings.append(rule.warn.format(
                    tok=tok, base=base, val=val,
                    eqval=("=" + val) if val else ""))
                continue
            if rule.error:
                res.errors.append(rule.error.format(tok=tok))
                continue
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