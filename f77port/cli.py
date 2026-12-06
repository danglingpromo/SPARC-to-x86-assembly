"""Command line interface for f77port.

Subcommands
-----------
init      create a .f77port.json project config (interactive or from a preset)
presets   list the known Sun WorkShop compiler presets
doctor    check that the local toolchain can actually run a port
explain   explain the FP-operation classes and what a ratio mismatch means
flags     translate Sun f77 flags to gfortran flags
compare   compare a SPARC reference listing against an x86-64 listing
normalize rewrite an x86-64 listing to reproduce SPARC rounding
pair      compile foo.f, compare vs foo.sparc.s, normalize (the main entry point)
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys

from . import __version__, flags as flags_mod, compare, normalize as norm_mod
from . import config as config_mod

PROG = "f77port"

EPILOG = """\
examples:
  # first time in a project: record how the SPARC build was made
  f77port init --preset solaris9

  # what sun flags did this compiler use? (prints gfortran equivalents)
  f77port flags --sun="-g -O -KPIC -DSYSV"

  # one file end to end: compile, compare, normalize, assemble
  f77port pair foo.f foo.sparc.s --compile

  # a named set: ./cases/myTest.{sparc,x86}.{f,F,s} -> myTest.new.x86.s
  f77port analyze ./cases myTest --compile

  # comparison only (no gfortran needed)
  f77port compare foo.sparc.s foo.x86.s --strict

  # rewrite an existing x86 listing for SPARC rounding behaviour
  f77port normalize foo.x86.s -o foo.new.x86.s

exit codes:
  0 success        1 tool/compile failure   2 file not found / bad strict result
  3 unsupported instruction                4 verification gate refused
  5 configuration error

the Sun f77 flag list is resolved in this order (first hit wins):
  --sun=... / positional  >  $F77PORT_SUN_FLAGS  >  .f77port.json  >  prompt
"""


def _read(path: str) -> str:
    return pathlib.Path(path).read_text(errors="replace")


# ---------------------------------------------------------------------------
# shared config resolution
# ---------------------------------------------------------------------------


def _resolve_config(args: argparse.Namespace) -> dict | None:
    """Resolve the project config from CLI / env / file / prompt.

    On success attaches ``args._config`` and returns it; on failure prints an
    error and returns None.
    """
    explicit: list[str] = list(getattr(args, "sun_flags", None) or [])
    for extra in getattr(args, "flag_string", None) or []:
        for tok in extra.replace(",", " ").split():
            if tok:
                explicit.append(tok)
    # legacy --sun-flags on `pair`
    for extra in getattr(args, "pair_sun_flags", None) or []:
        explicit.append(extra)

    try:
        # interactive=None lets config.resolve consult sys.stdin.isatty().
        # Forcing True here (the old behaviour when --no-prompt was absent)
        # made every command prompt even when stdin was not a terminal, so
        # ``input()`` raised EOFError or, worse, blocked on a real one.
        interactive = False if getattr(args, "no_prompt", False) else None
        cfg, source = config_mod.resolve(
            explicit_flags=explicit or None,
            preset=getattr(args, "preset", None),
            interactive=interactive,
            config_path=getattr(args, "config", None),
        )
    except config_mod.ConfigError as exc:
        print(f"{PROG}: configuration error: {exc}", file=sys.stderr)
        print(f"hint: run '{PROG} init' or '{PROG} --help'", file=sys.stderr)
        return None

    if getattr(args, "verbose", False):
        print(f"{PROG}: sun flags from {source}: "
              f"{' '.join(cfg['sun_flags'])}", file=sys.stderr)
    args._config = cfg  # type: ignore[attr-defined]
    args._config_source = source  # type: ignore[attr-defined]
    return cfg


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> int:
    target = pathlib.Path(args.file or config_mod.CONFIG_NAME)
    if target.exists() and not args.force:
        print(f"{PROG}: {target} already exists (use --force to overwrite)",
              file=sys.stderr)
        return 5

    if args.preset:
        if args.preset not in config_mod.PRESETS:
            print(f"{PROG}: unknown preset {args.preset!r}; known: "
                  f"{', '.join(config_mod.PRESETS)}", file=sys.stderr)
            return 5
        cfg = dict(config_mod.MINIMAL_CONFIG)
        cfg["sun_flags"] = list(config_mod.PRESETS[args.preset]["sun_flags"])
    elif args.sun:
        cfg = dict(config_mod.MINIMAL_CONFIG)
        cfg["sun_flags"] = [t for t in args.sun.replace(",", " ").split() if t]
    elif sys.stdin.isatty():
        cfg, _ = config_mod._interactive_prompt(config_mod.MINIMAL_CONFIG["sun_flags"])
    else:
        print(f"{PROG}: nothing to do; pass --preset or --sun, or run on a terminal",
              file=sys.stderr)
        return 5

    # -xarch= in the flag list is the best evidence of word size; an explicit
    # --sparc-mode still wins over it.  MINIMAL_CONFIG carries a default mode,
    # so drop it first or the derivation would never run.
    explicit_mode = args.sparc_mode
    derived_mode = flags_mod.translate(cfg["sun_flags"]).sparc_mode
    cfg.pop("sparc_mode", None)
    cfg.pop("sparc_bits", None)
    if explicit_mode:
        cfg["sparc_mode"] = explicit_mode
    elif derived_mode is not None:
        cfg["sparc_mode"] = derived_mode
    else:
        cfg["sparc_mode"] = config_mod.MINIMAL_CONFIG["sparc_mode"]
    cfg["sparc_bits"] = 64 if cfg["sparc_mode"] == "v9" else 32
    if args.compiler:
        cfg["compiler"] = args.compiler

    try:
        cfg = config_mod.validate(cfg)
    except config_mod.ConfigError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 5

    config_mod.save_config(target, cfg)
    print(f"wrote {target}")
    print(f"  sun_flags   : {' '.join(cfg['sun_flags'])}")
    print(f"  sparc_mode  : {cfg['sparc_mode']} ({cfg['sparc_bits']}-bit)")
    print(f"  compiler    : {cfg['compiler']}")
    gf = flags_mod.translate(cfg["sun_flags"])
    print(f"  -> gfortran : {' '.join(gf.gfortran_flags)}")
    if gf.sparc_mode is not None and gf.sparc_mode != cfg["sparc_mode"]:
        print(f"  note        : {cfg['sun_flags'][0] if cfg['sun_flags'] else ''}"
              f"... -xarch says {gf.sparc_mode}; config says {cfg['sparc_mode']}")
    if gf.warnings:
        print("  warnings:")
        for w in gf.warnings:
            print(f"    ! {w}")
    return 0


# ---------------------------------------------------------------------------
# presets / explain / doctor
# ---------------------------------------------------------------------------


def cmd_presets(_args: argparse.Namespace) -> int:
    print("known Sun WorkShop f77 presets:\n")
    for name, p in config_mod.PRESETS.items():
        print(f"  {name:<12} {' '.join(p['sun_flags'])}")
        print(f"  {'':<12} {p['note']}")
        gf = flags_mod.translate(p["sun_flags"])
        print(f"  {'':<12} -> {' '.join(gf.gfortran_flags)}\n")
    print("use with:  f77port init --preset <name>")
    return 0


def cmd_dialect(args: argparse.Namespace) -> int:
    """Say whether a listing is SPARC or x86-64, and what gave it away.

    The question comes up before any comparison: a file named .sparc.s that is
    actually x86 makes every ratio meaningless, and the report then blames the
    arithmetic. Naming the dialect first turns a long detour into a one-line
    answer.

    Registers decide it, not mnemonics. The classifier's SPARC table only names
    the operations it cares about, so most SPARC mnemonics fall through to INT
    and an x86 listing "parses" as SPARC without complaint. %g/%o/%l/%i/%f and
    %sp/%fp cannot be confused with %r*/%e*/%xmm/%ymm/%st.
    """
    from . import asmparse, compare, sets as sets_mod

    path = pathlib.Path(args.listing)
    if not path.is_file():
        print(f"{PROG}: file not found: {path}", file=sys.stderr)
        return 2

    text = _read(str(path))
    if not text.strip():
        print(f"{PROG}: empty file: {path}", file=sys.stderr)
        return 2

    # A build log or an object file is not a listing at all. Saying "x86" for
    # an ELF object would be worse than useless: it is a confident answer to a
    # question the file cannot answer.
    if compare._looks_like_binary(asmparse.parse(text, asmparse.X86), text):
        print(f"{path.name}: not a listing (binary)")
        return 2
    lines = asmparse.parse(text, asmparse.SPARC)
    if compare._looks_like_build_log(lines):
        print(f"{path.name}: not a listing (build log)")
        return 2
    if compare._looks_like_fortran(lines):
        print(f"{path.name}: not a listing (Fortran source)")
        return 2

    dialect = sets_mod._dialect_of(lines)
    if not dialect:
        print(f"{path.name}: unknown -- no SPARC or x86-64 registers found")
        return 2

    # Count the registers that decided it, so the answer is checkable rather
    # than an assertion the reader has to take on faith.
    sparc_regs = x86_regs = 0
    for ln in lines:
        if ln.kind is not asmparse.Kind.INSTR:
            continue
        for op in ln.operands:
            tok = op.strip().lower()
            if not tok.startswith("%"):
                continue
            if tok.startswith(("%g", "%o", "%l", "%i", "%f", "%sp", "%fp")):
                sparc_regs += 1
            elif tok.startswith(("%r", "%e", "%xmm", "%ymm", "%zmm", "%st")):
                x86_regs += 1

    if args.json:
        import json
        print(json.dumps({
            "file": str(path),
            "dialect": dialect,
            "sparc_registers": sparc_regs,
            "x86_registers": x86_regs,
        }, indent=2))
    else:
        print(f"{path.name}: {dialect}")
        print(f"  sparc registers: {sparc_regs}")
        print(f"  x86   registers: {x86_regs}")
    return 0


def cmd_explain(_args: argparse.Namespace) -> int:
    from .opclass import OpClass, FP_CLASSES, VARIANCE_CLASSES

    print("""
FP operation classes
====================
The tool counts *semantic* floating-point operations, not raw instructions, so a
SPARC listing and an x86-64 listing are comparable.  Unrolling does not change
the ratios; it only changes absolute counts (reported as the unroll factor).

classes that must MATCH (rounding fingerprint):
""")
    for c in sorted(FP_CLASSES, key=lambda x: x.value):
        print(f"  {c.value:<9} {_CLASS_DOC.get(c.value, '')}")

    print("\nclasses that must be ABSENT on a faithful x86 build (variance sources):")
    for c in sorted(VARIANCE_CLASSES, key=lambda x: x.value):
        print(f"  {c.value:<9} {_CLASS_DOC.get(c.value, '')}")

    print("""
reading the ratio check
=======================
  OK                       both compilers perform the same FP operations.
                           Remaining deltas are rounding / libm only.
  classes only on SPARC    the x86 build computes LESS math  -> look for an
                           #ifdef branch, a removed loop, or an optimized-away
                           expression in the source.
  classes only on x86      the x86 build computes MORE math  -> vectorised
                           reduction, inlined helper, or duplicated expression.
  a class share differs    a different expression is being evaluated.

reading the leak check
======================
  fma present      -> rebuild with -ffp-contract=off (audit set already does)
  x87 present      -> rebuild with -mfpmath=sse; audit long double / REAL*16
  packed present   -> rebuild with -fno-tree-vectorize; check -xvector was unused
  transc_inline    -> inline x87 transcendental; do not use -mfpmath=387

the numerics contract
=====================
  + - * / SQRT and conversions : bit-identical
  EXP/LOG/SIN/COS/POW (**)     : a few ulp (libm kernel difference) -> tolerance
  see docs/FLOATING_POINT.md for the full rationale.
""")
    return 0


_CLASS_DOC = {
    "fmul": "multiply",
    "fadd": "add",
    "fsub": "subtract",
    "fdiv": "divide",
    "fsqrt": "square root (correctly rounded on both ISAs)",
    "fcom": "compare / min / max",
    "fcvt": "int<->float conversion",
    "fneg": "negate (bit exact)",
    "fabs": "absolute value (bit exact)",
    "fma": "fused multiply-add: ONE rounding instead of two -> variance source",
    "x87": "80-bit extended intermediate -> variance source",
    "packed": "packed/vector FP (VIS or SSE pd/ps) -> variance source",
    "transc_inline": "inline x87 transcendental -> variance source",
}


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True
    print(f"{PROG} {__version__}")
    print(f"  python      : {sys.version.split()[0]} ({sys.executable})")

    for tool, required in (("gfortran", True), ("gcc", True), ("ar", False), ("nm", False)):
        path = shutil.which(tool)
        if path:
            print(f"  {tool:<11} : {path}")
        else:
            mark = "MISSING" if required else "missing (optional)"
            print(f"  {tool:<11} : {mark}")
            if required:
                ok = False

    gf = shutil.which("gfortran")
    if gf:
        out = subprocess.run([gf, "--version"], capture_output=True, text=True).stdout
        print(f"  gfortran ver: {out.splitlines()[0] if out else '?'}")
        # check that the audit flags are actually accepted
        probe = subprocess.run(
            [gf, "-O1", "-ffp-contract=off", "-mfpmath=sse", "-march=x86-64",
             "-std=legacy", "-x", "f77", "-c", "-o", "/dev/null", "-"],
            input="      program t\n      end\n", capture_output=True, text=True)
        print(f"  audit flags : {'accepted' if probe.returncode == 0 else 'REJECTED'}")
        if probe.returncode != 0:
            print("    " + probe.stderr.strip().splitlines()[0], file=sys.stderr)
            ok = False

    cfgpath = config_mod.find_config(".")
    if cfgpath:
        print(f"  config      : {cfgpath}")
        try:
            cfg = config_mod.validate(config_mod.load_config(cfgpath))
            print(f"    sun_flags : {' '.join(cfg['sun_flags'])}")
            print(f"    sparc     : {cfg['sparc_mode']} ({cfg['sparc_bits']}-bit)")
        except config_mod.ConfigError as exc:
            print(f"    INVALID: {exc}", file=sys.stderr)
            ok = False
    else:
        print(f"  config      : none found (run '{PROG} init')")

    print()
    print("doctor: " + ("OK, ready to port" if ok else "problems found (see above)"))
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------


def cmd_flags(args: argparse.Namespace) -> int:
    cfg = _resolve_config(args)
    if cfg is None:
        return 5
    tr = flags_mod.translate(cfg["sun_flags"], audit=not args.fast)
    print(f"sun f77 flags   : {' '.join(cfg['sun_flags'])}")
    print(f"gfortran flags  : {tr.render()}")
    print(f"sparc target    : {cfg['sparc_mode']} ({cfg['sparc_bits']}-bit)")
    if args.audit_summary:
        print("\naudit set rationale:")
        for line in _AUDIT_RATIONALE:
            print(f"  {line}")
    if tr.warnings:
        print("\nwarnings:")
        for w in tr.warnings:
            print(f"  ! {w}")
    if tr.errors:
        print("\nerrors:")
        for e in tr.errors:
            print(f"  x {e}")
        return 1
    return 0


_AUDIT_RATIONALE = [
    "-O1                     matches the SPARC -O optimisation level without",
    "                        enabling vectorisation",
    "-ffp-contract=off       SPARC has no FMA; prevent fused a*b+c rounding",
    "-fno-fast-math          keep strict IEEE (SPARC reference was strict)",
    "-fno-tree-vectorize     no packed/reordered reductions",
    "-mfpmath=sse            no 80-bit x87 intermediates",
    "-march=x86-64           disable FMA/AVX so builds are reproducible",
    "-std=legacy             accept F77 extensions Sun f77 allowed",
    "-fno-automatic          Sun f77 locals were static; match that",
    "-finit-local-zero       Sun f77 BSS was zero-filled; match that",
    "-ffixed-line-length-none  Sun allowed long source lines",
    "-frecord-marker=4       unformatted I/O matches Sun's 4-byte markers",
]


# ---------------------------------------------------------------------------
# compare
# ---------------------------------------------------------------------------


def cmd_compare(args: argparse.Namespace) -> int:
    for p in (args.sparc, args.x86):
        if not pathlib.Path(p).is_file():
            print(f"{PROG}: file not found: {p}", file=sys.stderr)
            return 2
    rep = compare.build_report(_read(args.sparc), _read(args.x86))
    if args.fingerprint:
        from . import fingerprint as fp_mod
        print(fp_mod.encode(rep))
    elif args.receipt:
        # Prefer the set name ("foo") over the literal file name; fall back to
        # the stem so a plain "foo.s" still reads sensibly.
        base = pathlib.Path(args.sparc).name
        name = base.replace(".sparc.s", "")
        if name == base:
            name = pathlib.Path(args.sparc).stem
        print(rep.receipt(name))
    else:
        print(rep.render())
    ok = rep.ratios.ok and rep.leaks.clean and not rep.empty
    if args.json:
        import json
        print(json.dumps(_report_dict(rep), indent=2))
    if ok:
        return 0
    return 0 if not args.strict else 2


def _report_dict(rep) -> dict:
    return {
        "sparc_fp_total": rep.sparc_hist.total_fp,
        "x86_fp_total": rep.x86_hist.total_fp,
        "unroll_factor": round(rep.ratios.unroll_factor, 4),
        "classes": {
            k: {"sparc": rep.ratios.sparc.get(k, 0), "x86": rep.ratios.x86.get(k, 0)}
            for k in sorted(set(rep.ratios.sparc) | set(rep.ratios.x86))
        },
        "ratio_ok": rep.ratios.ok,
        "worst_deviation": round(rep.ratios.worst_deviation, 4),
        "only_in_sparc": rep.ratios.only_in_sparc,
        "only_in_x86": rep.ratios.only_in_x86,
        "leaks": rep.leaks.leaks,
        "leaks_clean": rep.leaks.clean,
        "loop_ratio_ok": (rep.loop_ratios.ok if rep.loop_ratios else None),
    }


# ---------------------------------------------------------------------------
# normalize
# ---------------------------------------------------------------------------


def cmd_normalize(args: argparse.Namespace) -> int:
    if not pathlib.Path(args.input).is_file():
        print(f"{PROG}: file not found: {args.input}", file=sys.stderr)
        return 2
    res = norm_mod.normalize(
        _read(args.input),
        expand_fmas=not args.no_fma,
        add_guard=not args.no_guard,
        shim_calls=args.shims,
        check=not args.no_verify,
    )
    if res.unsupported:
        print(f"{PROG}: UNSUPPORTED: {res.unsupported}", file=sys.stderr)
        print("  this construct cannot be rewritten without guessing; "
              "compile with the audit flag set instead", file=sys.stderr)
        return 3
    if res.verify is not None and not res.verify.ok:
        print(f"{PROG}: verification gate failed; output NOT written:", file=sys.stderr)
        for p in res.verify.problems:
            print(f"  - {p}", file=sys.stderr)
        return 4

    out = pathlib.Path(args.output or
                       (str(args.input).replace(".s", "") + ".new.x86.s"))
    out.write_text(res.text)
    print(f"wrote {out}")
    if res.guard:
        print(f"  MXCSR guards : {res.guard.guards_inserted} "
              f"(restores {res.guard.restore_inserted})")
        for nline in res.guard.notes:
            print(f"  note         : {nline}")
    if res.shims:
        print(f"  shim rewrites: {res.shims.rewritten}")
    if args.verify_partial:
        print("  verification : PASS")
    return 0


# ---------------------------------------------------------------------------
# pair
# ---------------------------------------------------------------------------


def cmd_pair(args: argparse.Namespace) -> int:
    src_path = pathlib.Path(args.source)
    if not src_path.is_file():
        print(f"{PROG}: source not found: {src_path}", file=sys.stderr)
        return 2
    sparc_asm = pathlib.Path(args.sparc_asm)
    if not sparc_asm.is_file():
        print(f"{PROG}: SPARC assembly not found: {sparc_asm}", file=sys.stderr)
        return 2

    cfg = _resolve_config(args)
    if cfg is None:
        return 5

    compiler_name = args.compiler or cfg.get("compiler", "gfortran")
    compiler = shutil.which(compiler_name)
    if compiler is None:
        print(f"{PROG}: compiler not found: {compiler_name}", file=sys.stderr)
        return 1

    tr = flags_mod.translate(cfg["sun_flags"], audit=not args.fast)
    if tr.warnings and args.verbose:
        for w in tr.warnings:
            print(f"! {w}", file=sys.stderr)

    extra = list(cfg.get("extra_compiler_flags") or [])
    extra.extend(args.extra or [])

    out_asm = pathlib.Path(args.out_asm or (src_path.stem + ".x86.s"))
    cmd = [compiler, *extra, *tr.gfortran_flags, "-S", str(src_path), "-o", str(out_asm)]
    print("compiling:", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        print(f"{PROG}: compile failed", file=sys.stderr)
        return 1
    if proc.stderr.strip() and args.verbose:
        print(proc.stderr, file=sys.stderr)

    rep = compare.build_report(sparc_asm.read_text(), out_asm.read_text())
    print(rep.render())

    # The verdict gates the write. It used to be printed and then ignored, so a
    # FAIL still produced a .new.x86.o -- a valid-looking object that had never
    # been checked. The gate is Report.ok, not the class shares: two compilers
    # may emit different sequences for the same IEEE computation, so a share
    # deviation is the optimiser's personality. What is checked is categorical:
    # no variance op, and two real listings.
    if not rep.ok:
        print(f"\n{PROG}: comparison failed; normalized output NOT written:",
              file=sys.stderr)
        if rep.empty:
            print(f"  - no floating-point operations found in either listing",
                  file=sys.stderr)
        for k, v in rep.leaks.leaks.items():
            print(f"  - variance op present on x86: {k} x{v}", file=sys.stderr)
        if rep.ratios.only_in_sparc:
            print("  - FP classes only on SPARC side: "
                  + ", ".join(rep.ratios.only_in_sparc), file=sys.stderr)
        if rep.ratios.only_in_x86:
            print("  - FP classes only on x86 side: "
                  + ", ".join(rep.ratios.only_in_x86), file=sys.stderr)
        if rep.ratios.worst_deviation > 0.25:
            worst = max(rep.ratios.deviations.items(), key=lambda kv: kv[1])
            print(f"  - class {worst[0]} share differs by {worst[1]:.3f}",
                  file=sys.stderr)
        return 4

    res = norm_mod.normalize(out_asm.read_text(),
                             expand_fmas=not args.no_fma,
                             add_guard=not args.no_guard,
                             shim_calls=args.shims,
                             check=not args.no_verify)
    if res.unsupported:
        print(f"\n{PROG}: NORMALIZE UNSUPPORTED: {res.unsupported}", file=sys.stderr)
        return 3
    if res.verify is not None and not res.verify.ok:
        print(f"\n{PROG}: verification failed; normalized output NOT written:",
              file=sys.stderr)
        for p in res.verify.problems:
            print(f"  - {p}", file=sys.stderr)
        return 4

    norm_out = pathlib.Path(args.out_normalized
                              or (src_path.stem + ".new.x86.s"))
    norm_out.write_text(res.text)
    print(f"\nnormalized assembly written to {norm_out}")

    if args.compile:
        obj = norm_out.with_suffix(".o")
        cc = shutil.which("gcc")
        if cc is None:
            print(f"{PROG}: gcc not found; cannot assemble normalized output",
                  file=sys.stderr)
            return 1
        cproc = subprocess.run([cc, "-c", "-g", str(norm_out), "-o", str(obj)],
                               capture_output=True, text=True)
        if cproc.returncode != 0:
            print(cproc.stderr, file=sys.stderr)
            print(f"{PROG}: assembling normalized output failed", file=sys.stderr)
            return 1
        print(f"object written to {obj}")

    print("\nnext: splice the object into your Makefile in place of the "
          "compiler-generated one (docs/ASM_WORKFLOW.md section 5)")

    # Numeric check, if a reference was saved from the target machine. This is
    # the only number in the whole report that describes accuracy: the class
    # shares above describe how two compilers chose to emit code, and two
    # compilers may emit entirely different sequences for arithmetic that is
    # bit-identical.
    _report_numeric(src_path, cfg, compiler_name, args)
    return 0


def _report_numeric(src_path: pathlib.Path, cfg: dict, compiler_name: str,
                    args: argparse.Namespace) -> None:
    """Run the numeric probe if a saved reference exists, and report it."""
    from . import numeric as num_mod

    ref = num_mod.reference_for(src_path)
    if not ref.is_file():
        print(f"\nnumeric : not checked -- no reference at {ref.name}")
        print(f"          (run 'f77port numeric' on the target machine to make "
              f"one)")
        return
    res = num_mod.check(src_path, ref, compiler_name,
                        flags=None,
                        cases=getattr(args, "cases", 0) or 0)
    if res is None:
        print("\nnumeric : not checked -- the probe could not be built here")
        return
    print()
    print(num_mod.format_result(res))
    if not res.ok:
        print(f"  the numeric result is the accuracy measure; the class-share "
              f"numbers above are not", file=sys.stderr)


# ---------------------------------------------------------------------------
# numeric
# ---------------------------------------------------------------------------


def _stem_of(src) -> str:
    """Strip a set suffix: ``foo.sparc.f`` -> ``foo``.

    The driver and reference files are named from this, so ``analyze DIR NAME``
    and ``numeric DIR NAME`` agree on what NAME means.
    """
    name = src.name
    for suffix in (".sparc.f", ".sparc.F", ".f", ".F", ".for", ".f77"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return src.stem


# ---------------------------------------------------------------------------
# improve
# ---------------------------------------------------------------------------


def cmd_improve(args: argparse.Namespace) -> int:
    """The whole chain for one routine, with every filename derived.

    Deliberately one command rather than four. The steps have an order that
    matters -- compare before normalizing, normalize before assembling, probe
    before believing the ratios -- and making the user remember it meant the
    accuracy check was the one that got skipped.
    """
    from . import numeric as num_mod
    from . import sets as sets_mod

    directory = pathlib.Path(args.directory)
    name = args.name
    if not directory.is_dir():
        print(f"{PROG}: not a directory: {directory}", file=sys.stderr)
        return 2

    cfg = _resolve_config(args)
    if cfg is None:
        return 5
    compiler_name = args.compiler or cfg.get("compiler", "gfortran")

    # No NAME means the whole directory: a real archive dir has many routines
    # and the Makefile compiles all of them. Naming each one was a shell loop
    # the user had to write, and a routine they forgot kept the plain build.
    if name is None:
        try:
            sets_found = sets_mod.discover_all(directory)
        except sets_mod.SetError as exc:
            print(f"{PROG}: {exc}", file=sys.stderr)
            return 2
        worst = 0
        for files in sets_found:
            code = _improve_one(files.directory, files.name, cfg,
                                compiler_name, args)
            worst = max(worst, code)
        return worst

    return _improve_one(directory, name, cfg, compiler_name, args)


def _improve_one(directory: pathlib.Path, name: str, cfg: dict,
                 compiler_name: str, args: argparse.Namespace) -> int:
    """The chain for a single set. Returns the exit code."""
    from . import numeric as num_mod
    from . import sets as sets_mod

    print(f"=== {name} ===")
    try:
        res = sets_mod.analyze(
            directory, name, compiler=compiler_name,
            sun_flags=cfg["sun_flags"],
            extra_flags=(cfg.get("extra_compiler_flags") or [])
            + (args.extra or []),
            # getattr: a caller that builds its own Namespace (the tests do)
            # has no reason to know about a flag added later, and a missing
            # attribute should mean "off", not an AttributeError.
            rebuild_x86=getattr(args, "rebuild_x86", False),
            level=getattr(args, "level", "safe"),
            write=True)
    except sets_mod.SetError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    print(sets_mod.render(res))

    # analyze writes NAME.new.x86.s, which is also the name build-lib reads,
    # so there is nothing to stage and no second copy to drift. Keeping a second copy under a
    # second name meant one of them could go stale and be built by mistake.
    staged = res.new_asm

    num_res = None
    src = res.files.sparc_source
    if src is not None:
        ref = num_mod.reference_for(src)
        if ref.is_file():
            num_res = num_mod.check(src, ref, compiler_name,
                                    cases=args.cases)
        if num_res is not None:
            print()
            print(num_mod.format_result(num_res))
        else:
            print()
            print(f"numeric   : not checked -- no reference at {ref.name}")
            print(f"            make one with: f77port numeric "
                  f"{directory} {name} --dump-driver")

    print()
    if res.ok:
        print(f"verdict   : PASS"
              + ("" if num_res is None
                 else ("  numeric match" if num_res.ok
                      else "  BUT numeric differs")))
        if staged is not None:
            print(f"verified  : {staged}")
            print()
            print("next:")
            print(f"  uv run f77port build-lib {directory} "
                  f"--sun=\"{' '.join(cfg['sun_flags'])}\" --name yourlib")
            print(f"  (build-lib prefers {staged.name} over recompiling the "
                  f"Fortran)")
    else:
        # The problems were already listed in the report above; repeating them
        # here doubled the text the user has to read and retype on failure.
        print("verdict   : FAIL -- nothing was staged for the archive")

    if args.json:
        import json
        doc = _analysis_dict(res)
        doc["staged"] = str(staged) if staged else None
        if num_res is not None:
            doc["numeric"] = {
                "match": num_res.ok,
                "cases": num_res.cases,
                "worst_deviation": num_res.worst_deviation,
                "worst_deviation_pct": num_res.worst_deviation * 100,
            }
        print()
        print(json.dumps(doc, indent=2))

    # A variance leak or a bad input fails. A numeric difference fails too --
    # it is the accuracy measure, and reporting PASS on differing numbers is
    # the contradiction this tool keeps having to unlearn.
    if not res.ok:
        return 2
    if num_res is not None and not num_res.ok:
        return 3
    return 0


def cmd_numeric(args: argparse.Namespace) -> int:
    """Probe a routine with generated inputs and diff the numbers."""
    import pathlib
    import tempfile

    from . import numeric as num_mod

    src = pathlib.Path(args.source)
    # 'numeric DIR NAME' mirrors 'analyze DIR NAME': resolve NAME against DIR
    # so the same set the assembly pass looked at is the one probed. A bare
    # file path in the first position still works, which is what a one-off
    # probe of an arbitrary source looks like.
    if args.stem:
        src = pathlib.Path(args.source) / f"{args.stem}.sparc.f"
        if not src.is_file():
            alt = pathlib.Path(args.source) / f"{args.stem}.sparc.F"
            if alt.is_file():
                src = alt
    if not src.is_file():
        print(f"{PROG}: source not found: {src}", file=sys.stderr)
        return 2
    try:
        sig = num_mod.parse_signature(src.read_text(errors="replace"))
    except num_mod.NumericError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    driver = num_mod.generate_driver(sig, cases=args.cases)

    # The driver and the reference are named from the stem, not from whatever
    # the shell's cwd happens to be. A redirect would land in the caller's
    # directory and silently diverge from the set the arguments named, which is
    # the kind of mismatch this tool exists to eliminate. The convention matches
    # the input: NAME.sparc.f -> NAME.numprobe.f and NAME.numprobe.sparc.txt.
    stem = args.stem or _stem_of(src)
    if args.dump_driver or args.output:
        dest = pathlib.Path(args.output) if args.output else \
            src.with_name(f"{stem}.numprobe.f")
        dest.write_text(driver)
        print(f"driver written to {dest}")
        print(f"  on the SPARC machine: f77 <your flags> "
              f"{dest.name} {src.name} -o {stem}.numprobe")
        print(f"  then save its output as {stem}.numprobe.sparc.txt")
        if args.print_driver:
            print()
            print(driver)
        return 0
    if args.print_driver:
        print(driver)
        return 0

    if args.reference is not None:
        # Bare --reference means "the file this tool told you to save". Naming
        # it once in the message and meaning it the next time you run is worth
        # more than the flag's flexibility.
        ref = pathlib.Path(args.reference) if args.reference else \
            src.with_name(f"{stem}.numprobe.sparc.txt")
        if not ref.is_file():
            print(f"{PROG}: reference not found: {ref}", file=sys.stderr)
            print(f"  run the driver on the SPARC machine and save its stdout "
                  f"there as {ref.name}", file=sys.stderr)
            return 2
        # The reference came from the SPARC machine. Reproduce it here by
        # building the same driver locally and diffing the two texts.
        try:
            with tempfile.TemporaryDirectory() as td:
                here = num_mod.compile_and_run(
                    driver, [src], args.compiler or "gfortran",
                    pathlib.Path(td), args.extra)
        except num_mod.NumericError as exc:
            print(f"{PROG}: {exc}", file=sys.stderr)
            return 1
        res = num_mod.compare_with_deviation(ref.read_text(), here)
    else:
        print(f"{PROG}: nothing to compare against", file=sys.stderr)
        print(f"  run this driver on the SPARC machine, save its output, and "
              f"pass it as --reference", file=sys.stderr)
        print(f"  the driver was:\n", file=sys.stderr)
        print(driver)
        return 2

    if args.json:
        import json
        print(json.dumps({
            "routine": sig.name,
            "match": res.ok,
            "cases": res.cases,
            "worst_case": res.worst_case,
            "worst_deviation": res.worst_deviation,
            "worst_deviation_pct": res.worst_deviation * 100,
            "problems": res.problems,
        }, indent=2))
    else:
        print(num_mod.format_result(res))
    return 0 if res.ok else 3


# ---------------------------------------------------------------------------
# build-lib
# ---------------------------------------------------------------------------


def cmd_build_lib(args: argparse.Namespace) -> int:
    """Build a static library from a directory of Fortran sources.

    Sources named ``*.f77port.f`` are treated as port targets: if a matching
    ``<stem>.new.x86.s`` sits next to them, that pre-verified assembly is
    assembled and used *instead of* recompiling the Fortran. Everything else is
    compiled normally. The result is a single ``.a``.

    This is the last mile of the port: the assembly the comparison tool signed
    off on becomes the object that ends up in the archive, with no manual
    splicing and no chance of the wrong object being picked up.
    """
    src_dir = pathlib.Path(args.directory)
    if not src_dir.is_dir():
        print(f"{PROG}: not a directory: {src_dir}", file=sys.stderr)
        return 2

    lib_name = args.name if args.name.startswith("lib") else "lib" + args.name
    if not lib_name.endswith(".a"):
        lib_name += ".a"
    lib_path = pathlib.Path(args.output or (src_dir / lib_name))

    cfg = _resolve_config(args)
    if cfg is None:
        return 5
    compiler_name = args.compiler or cfg.get("compiler", "gfortran")
    compiler = shutil.which(compiler_name)
    if compiler is None:
        print(f"{PROG}: compiler not found: {compiler_name}", file=sys.stderr)
        return 1
    cc = shutil.which("gcc")
    ar = shutil.which("ar")
    if cc is None or ar is None:
        print(f"{PROG}: gcc and ar are required to build a library",
              file=sys.stderr)
        return 1

    tr = flags_mod.translate(cfg["sun_flags"], audit=not args.fast)
    extra = list(cfg.get("extra_compiler_flags") or [])
    extra.extend(args.extra or [])
    fflags = [*extra, *tr.gfortran_flags]

    # Skip the set's SPARC reference source. NAME.sparc.f is the same program as
# NAME.f, kept so the analysis can see what was compiled on Solaris. Compiling
# both puts two definitions of every symbol in the archive -- the linker then
# refuses it as a duplicate, which is a confusing way to learn the rule.
    for_f = sorted(p for p in src_dir.iterdir()
                   if p.suffix in (".f", ".f77", ".for", ".F")
                   and not p.name.endswith((".sparc.f", ".sparc.F")))
    for_c = sorted(p for p in src_dir.iterdir() if p.suffix == ".c")
    if not for_f and not for_c:
        print(f"{PROG}: no Fortran or C sources in {src_dir}", file=sys.stderr)
        return 2

    obj_dir = pathlib.Path(args.objdir or (src_dir / "obj"))
    obj_dir.mkdir(parents=True, exist_ok=True)

    objects: list[pathlib.Path] = []
    verified: list[str] = []
    plain: list[str] = []

    for src in for_f:
        stem = src.stem
        obj = obj_dir / (stem + ".o")
        norm_asm = args.asm_dir and pathlib.Path(args.asm_dir) / (stem + ".new.x86.s")
        if norm_asm is None or not norm_asm.exists():
            norm_asm = src.with_name(stem + ".new.x86.s")
        if norm_asm.exists():
            cmd = [cc, "-c", "-g", "-O1", str(norm_asm), "-o", str(obj)]
            what = f"verified asm {norm_asm.name}"
            verified.append(stem)
        else:
            cmd = [compiler, *fflags, "-c", str(src), "-o", str(obj)]
            what = "compiled (no verified asm)"
            plain.append(stem)
        if args.verbose:
            print("  " + " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"{PROG}: build failed for {src.name}", file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            return 1
        if proc.stderr.strip() and args.verbose:
            print(proc.stderr, file=sys.stderr)
        print(f"  {src.name:<28} -> {obj.name:<20} {what}")
        objects.append(obj)

    for src in for_c:
        obj = obj_dir / (src.stem + ".o")
        cmd = [cc, "-c", "-g", "-O1", str(src), "-o", str(obj)]
        if args.verbose:
            print("  " + " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"{PROG}: build failed for {src.name}", file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            return 1
        print(f"  {src.name:<28} -> {obj.name:<20} compiled (C)")
        objects.append(obj)

    if lib_path.exists():
        lib_path.unlink()
    proc = subprocess.run([ar, "rcs", str(lib_path), *map(str, objects)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        print(f"{PROG}: ar failed", file=sys.stderr)
        return 1

    print()
    print(f"library : {lib_path}")
    print(f"objects : {len(objects)}")
    if verified:
        print(f"verified: {', '.join(verified)}")
    if plain:
        print(f"plain   : {', '.join(plain)}  "
              f"(these did NOT come from verified assembly)")
    print()
    print(f"link with: {compiler} ... -L{lib_path.parent} -l{lib_path.stem[3:]}")
    return 0


# ---------------------------------------------------------------------------
# analyze (set-based)
# ---------------------------------------------------------------------------


def cmd_analyze(args: argparse.Namespace) -> int:
    """Analyze a named file set: <name>.{sparc,x86}.{f,F,s} in a directory."""
    from . import sets as sets_mod

    # Discover first: a missing set is a more useful error than a missing flag.
    try:
        sets_mod.discover(args.directory, args.name)
    except sets_mod.SetError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    cfg = _resolve_config(args)
    if cfg is None:
        return 5

    try:
        res = sets_mod.analyze(
            args.directory,
            args.name,
            compiler=args.compiler or cfg.get("compiler", "gfortran"),
            sun_flags=cfg["sun_flags"],
            extra_flags=(cfg.get("extra_compiler_flags") or []) + (args.extra or []),
            compile_object=args.compile,
            # getattr: a caller that builds its own Namespace (the tests do)
            # has no reason to know about a flag added later, and a missing
            # attribute should mean "off", not an AttributeError.
            rebuild_x86=getattr(args, "rebuild_x86", False),
            level=getattr(args, "level", "safe"),
            write=not args.dry_run,
        )
    except sets_mod.SetError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.fingerprint:
        from . import fingerprint as fp_mod
        print(fp_mod.encode(res.report, res.verdict,
                            cands=len(getattr(res, "candidate_listings", ())),
                            no_compiler=getattr(res, "no_compiler", False)))
    elif args.receipt:
        print(sets_mod.receipt(res))
    else:
        print(sets_mod.render(res))

    # The numeric result, when a reference was saved from the target machine.
    # Printed after the report because it is the number that answers "is the
    # port correct?" -- the class shares above answer "did both compilers make
    # the same choices?", which is a different and much weaker question.
    num_res = _numeric_for_set(res, args)
    if num_res is not None and not args.json:
        print()
        print(num_mod_format(num_res))
    if args.json:
        import json
        doc = _analysis_dict(res)
        if num_res is not None:
            doc["numeric"] = {
                "match": num_res.ok,
                "cases": num_res.cases,
                "worst_case": num_res.worst_case,
                "worst_deviation": num_res.worst_deviation,
                "worst_deviation_pct": num_res.worst_deviation * 100,
                "problems": num_res.problems,
            }
        print(json.dumps(doc, indent=2))
    return 0 if res.ok else 2


def num_mod_format(res):
    from . import numeric as num_mod
    return num_mod.format_result(res)


def _numeric_for_set(res, args):
    """Run the numeric probe for an analyzed set, if a reference exists.

    Returns None when there is nothing to compare, which is reported as "not
    measured" rather than as a pass -- a routine that has never been through
    the numeric check has not been verified numerically.
    """
    from . import numeric as num_mod

    src = res.files.sparc_source
    if src is None:
        return None
    ref = num_mod.reference_for(src)
    if not ref.is_file():
        return None
    cfg_compiler = getattr(args, "compiler", None) or "gfortran"
    return num_mod.check(src, ref, cfg_compiler, cases=0)


def cmd_decode(args: argparse.Namespace) -> int:
    """Unpack a fingerprint code typed back from the air-gapped machine."""
    from . import fingerprint as fp_mod

    try:
        d = fp_mod.decode(args.code)
    except ValueError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        import json
        print(json.dumps(d, indent=2))
    else:
        print(fp_mod.describe(args.code))
    return 0 if d["verdict"] == "PASS" else 2


def cmd_verify(args: argparse.Namespace) -> int:
    """Check that the archive contains the guard the assembly inserts."""
    from . import verify as verify_mod

    try:
        res = verify_mod.verify(args.asm, args.lib)
    except verify_mod.VerifyError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        import json
        print(json.dumps({
            "asm": str(res.asm),
            "lib": str(res.lib),
            "asm_guards": res.asm_guards,
            "members": [{"name": m.name, "guards": m.guards,
                         "saves": m.saves, "restores": m.restores}
                        for m in res.members],
            "notes": res.notes,
            "problems": res.problems,
            "verdict": "MATCH" if res.ok else "MISMATCH",
        }, indent=2))
    else:
        print(verify_mod.render(res))
    return 0 if res.ok else 2


def _analysis_dict(res) -> dict:
    rep = res.report
    return {
        "set": res.files.name,
        "directory": str(res.files.directory),
        "verdict": res.verdict,
        "generated_x86": res.generated_x86,
        "files": {k: str(v) for k, v in res.files.found.items()},
        "outputs": {"asm": str(res.new_asm) if res.new_asm else None,
                    "obj": str(res.new_obj) if res.new_obj else None},
        "ratios": (rep.ratios.sparc if rep else None),
        "x86_ratios": (rep.ratios.x86 if rep else None),
        "unroll_factor": (round(rep.ratios.unroll_factor, 4) if rep else None),
        "ratio_ok": bool(rep.ratios.ok) if rep else None,
        "leaks": rep.leaks.leaks if rep else None,
        "instruction_diffs": res.diffs,
        "notes": res.notes,
        "problems": res.problems,
    }


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


class _Formatter(argparse.RawDescriptionHelpFormatter):
    pass


def _add_sun_source_opts(sp: argparse.ArgumentParser, *, long_form: bool) -> None:
    """Options controlling how the Sun f77 flags are obtained."""
    sp.add_argument("--sun", dest="flag_string", action="append", metavar="FLAGS",
                    help='Sun f77 flags as one quoted string, '
                         'e.g. --sun="-g -O -KPIC -DSYSV"')
    sp.add_argument("--preset", metavar="NAME",
                    help=f"use a known preset ({', '.join(config_mod.PRESETS)})")
    sp.add_argument("--config", metavar="FILE",
                    help=f"read settings from FILE instead of auto-finding "
                         f"{config_mod.CONFIG_NAME}")
    sp.add_argument("--no-prompt", action="store_true",
                    help="never prompt interactively; fail instead")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        formatter_class=_Formatter,
        description="Offline Sun f77 / SPARC -> x86-64 gfortran porting helper.\n"
                    "Finds and fixes Fortran files whose FP results drift in the port.",
        epilog=EPILOG)
    p.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="explain where settings came from")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    # -- init -------------------------------------------------------------
    sp = sub.add_parser(
        "init", help="create a .f77port.json project config",
        description="Record how the SPARC reference was built. Everything the tool "
                    "must not guess lives in .f77port.json.",
        formatter_class=_Formatter)
    sp.add_argument("--preset", metavar="NAME",
                    help=f"start from a known preset ({', '.join(config_mod.PRESETS)})")
    sp.add_argument("--sun", metavar="FLAGS",
                    help='Sun f77 flags, e.g. --sun="-g -O -KPIC -DSYSV"')
    sp.add_argument("--sparc-mode", choices=config_mod.SPARC_MODES,
                    help="SPARC target mode (v8=32-bit, v9=64-bit)")
    sp.add_argument("--compiler", help="Fortran compiler to use (default gfortran)")
    sp.add_argument("--file", help=f"write to this path (default {config_mod.CONFIG_NAME})")
    sp.add_argument("--force", action="store_true", help="overwrite an existing file")
    sp.set_defaults(func=cmd_init)

    # -- presets ----------------------------------------------------------
    sp = sub.add_parser(
        "presets", help="list known Sun WorkShop compiler presets",
        description="Known Sun WorkShop / Forte f77 build configurations and the "
                    "gfortran flags they translate to.",
        formatter_class=_Formatter)
    sp.set_defaults(func=cmd_presets)

    # -- explain ----------------------------------------------------------
    sp = sub.add_parser(
        "explain", help="explain operation classes and how to read a report",
        description="Reference for the FP operation classes and how to interpret "
                    "the ratio and leak checks.",
        formatter_class=_Formatter)
    sp.set_defaults(func=cmd_explain)

    # -- dialect ----------------------------------------------------------
    sp = sub.add_parser(
        "dialect",
        help="say whether a listing is SPARC or x86-64",
        description="Read one listing and name its dialect. Registers decide "
                    "it, not mnemonics: the classifier's SPARC table only "
                    "names the operations it cares about, so most SPARC "
                    "mnemonics fall through to INT and an x86 listing "
                    "'parses' as SPARC without complaint. %g/%o/%l/%i/%f and "
                    "%sp/%fp cannot be confused with %r*/%e*/%xmm/%ymm/%st.",
        formatter_class=_Formatter)
    sp.add_argument("listing", metavar="FILE",
                    help="assembly or disassembly to identify")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=cmd_dialect)

    # -- doctor -----------------------------------------------------------
    sp = sub.add_parser(
        "doctor", help="check the local toolchain is ready",
        description="Verify gfortran/gcc exist, accept the audit flags, and that "
                    "the project config is valid.",
        formatter_class=_Formatter)
    sp.set_defaults(func=cmd_doctor)

    # -- flags ------------------------------------------------------------
    sp = sub.add_parser(
        "flags", help="translate Sun f77 flags to gfortran flags",
        description="Show the closest gfortran flag set for a Sun f77 flag list.",
        formatter_class=_Formatter)
    sp.add_argument("sun_flags", nargs="*", metavar="FLAG",
                    help="Sun f77 flags (put -- before them: flags -- -g -O)")
    _add_sun_source_opts(sp, long_form=True)
    sp.add_argument("--fast", action="store_true",
                    help="emit a performance mapping (-O2 -march=native) instead "
                         "of the audit set")
    sp.add_argument("--audit-summary", action="store_true",
                    help="print why each audit flag is present")
    sp.set_defaults(func=cmd_flags)

    # -- compare ----------------------------------------------------------
    sp = sub.add_parser(
        "compare", help="compare SPARC vs x86 assembly",
        description="Static analysis: op-class histograms, variance-leak check, "
                    "dominant loop body, and an unroll-invariant ratio check.",
        formatter_class=_Formatter)
    sp.add_argument("sparc", metavar="SPARC.S", help="SPARC reference assembly")
    sp.add_argument("x86", metavar="X86.S", help="x86-64 assembly to check")
    sp.add_argument("--strict", action="store_true",
                    help="exit 2 if ratios or leaks fail (for CI/Makefile use)")
    sp.add_argument("--json", action="store_true", help="also print a JSON summary")
    sp.add_argument("--receipt", action="store_true",
                    help="print one short line instead of the full report "
                         "(for retyping by hand from another machine)")
    sp.add_argument("--fingerprint", action="store_true",
                    help="print a 28-hex-char code that encodes the whole "
                         "diagnosis; decode it with 'f77port decode'")
    sp.set_defaults(func=cmd_compare)

    # -- normalize --------------------------------------------------------
    sp = sub.add_parser(
        "normalize", help="rewrite x86 assembly for SPARC rounding",
        description="Split FMA into mul+add, insert an MXCSR guard, optionally "
                    "redirect transcendentals. Refuses to write on any residual "
                    "variance op.",
        formatter_class=_Formatter)
    sp.add_argument("input", metavar="X86.S", help="x86-64 assembly to rewrite")
    sp.add_argument("-o", "--output", metavar="OUT.S",
                    help="output path (default <input>.new.x86.s)")
    sp.add_argument("--no-fma", action="store_true", help="do not split FMAs")
    sp.add_argument("--no-guard", action="store_true", help="do not insert MXCSR guard")
    sp.add_argument("--no-verify", action="store_true", help="skip the verify gate")
    sp.add_argument("--shims", action="store_true",
                    help="redirect exp/log/sin/... to __f77port_* shims")
    sp.add_argument("--verify-partial", action="store_true",
                    help="print a PASS line on success")
    sp.set_defaults(func=cmd_normalize)

    # -- analyze (set-based) ----------------------------------------------
    sp = sub.add_parser(
        "analyze",
        help="analyze a named file set: DIR + NAME -> NAME.{sparc,x86}.{f,F,s}",
        description="Locate every file in the set NAME.{sparc,x86}.{f,F,s} inside "
                    "DIR, compare NAME.sparc.s against the x86 listing, and write "
                    "NAME.new.x86.s (plus NAME.new.x86.o with --compile). "
                    "NAME.sparc.s is required: the SPARC reference cannot be "
                    "generated on this machine. Existing files are never modified.",
        epilog="""\
examples:
  # analyze ./cases/myTest.{sparc.s, x86.s}
  f77port analyze ./cases myTest

  # compile NAME.x86.f here first (NAME.x86.s absent), then analyze + assemble
  f77port analyze ./cases myTest --compile

  # report only, write nothing
  f77port analyze ./cases myTest --dry-run

files understood (any subset; NAME.sparc.s is mandatory):
  NAME.sparc.f  NAME.sparc.F  NAME.sparc.s    Solaris 9 side (s required)
  NAME.x86.f    NAME.x86.F    NAME.x86.s      x86 side (compiled if s absent)

outputs:
  NAME.new.x86.s   normalized assembly (FMA split, MXCSR guard)
  NAME.new.x86.o   object, with --compile
""",
        formatter_class=_Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory containing the set's files")
    sp.add_argument("name", metavar="NAME",
                    help='set base name, e.g. "myTest"')
    _add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler", metavar="EXE",
                    help="Fortran compiler for NAME.x86.f (default: config/gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags inserted before -S")
    sp.add_argument("--level", choices=("safe", "aggressive", "experimental"),
                    default="safe",
                    help="normalization intensity, like -O levels: 'safe' "
                         "(default) splits FMAs and inserts the MXCSR guard; "
                         "'aggressive' also redirects libm calls to the "
                         "Sun-compatible shims, trading bit-identity for "
                         "behavioural identity -- confirm with 'f77port "
                         "numeric'")
    sp.add_argument("--compile", action="store_true",
                    help="also assemble NAME.new.x86.s into NAME.new.x86.o")
    sp.add_argument("--dry-run", action="store_true",
                    help="analyze and report only; write no files")
    sp.add_argument("--json", action="store_true", help="also print a JSON summary")
    sp.add_argument("--receipt", action="store_true",
                    help="print one short line instead of the full report "
                         "(for retyping by hand from another machine)")
    sp.add_argument("--fingerprint", action="store_true",
                    help="print a 28-hex-char code that encodes the whole "
                         "diagnosis; decode it with 'f77port decode'")
    sp.set_defaults(func=cmd_analyze)

    # -- decode -----------------------------------------------------------
    sp = sub.add_parser(
        "decode", help="unpack a --fingerprint code back into a diagnosis",
        description="The target machine is air-gapped: assembly cannot be "
                    "copied back, but a 28-hex-char code can be typed. This "
                    "turns that code back into the verdict, the leak classes "
                    "and the deviation that produced it.",
        formatter_class=_Formatter)
    sp.add_argument("code", metavar="CODE",
                    help="fingerprint as printed by --fingerprint, e.g. "
                         "01E0-2514-413B-0000-0000-0000-9601")
    sp.add_argument("--json", action="store_true", help="print the decoded dict")
    sp.set_defaults(func=cmd_decode)

    # -- pair -------------------------------------------------------------
    sp = sub.add_parser(
        "pair", help="compile a source file, compare vs SPARC, normalize",
        description="The main entry point. Compiles foo.f with the mapped flags, "
                    "compares the result against foo.sparc.s, then rewrites the "
                    "x86 assembly so it reproduces SPARC rounding.",
        formatter_class=_Formatter)
    sp.add_argument("source", metavar="SOURCE", help="Fortran source (foo.f)")
    sp.add_argument("sparc_asm", metavar="SPARC.S",
                    help="reference SPARC assembly (foo.sparc.s)")
    _add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--sun-flags", dest="pair_sun_flags", nargs="*", metavar="FLAG",
                    help="Sun f77 flags (legacy form; prefer --sun)")
    sp.add_argument("--compiler", help="Fortran compiler (default from config/gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags inserted before -S")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping (after validation)")
    sp.add_argument("--out-asm", metavar="FILE", help="path for the compiled x86 asm")
    sp.add_argument("--out-normalized", metavar="FILE",
                    help="path for the normalized asm")
    sp.add_argument("--no-fma", action="store_true")
    sp.add_argument("--no-guard", action="store_true")
    sp.add_argument("--no-verify", action="store_true")
    sp.add_argument("--shims", action="store_true")
    sp.add_argument("--compile", action="store_true",
                    help="also assemble the normalized output with gcc")
    sp.set_defaults(func=cmd_pair)

    # -- build-lib ---------------------------------------------------------
    sp = sub.add_parser(
        "build-lib",
        help="build a .a from a directory, using verified asm where available",
        description="Compile every Fortran/C source in a directory into a single "
                    "static library. A source is compiled from its "
                    "<stem>.new.x86.s when that verified assembly exists, and "
                    "from the Fortran otherwise, so the arithmetic that was "
                    "checked is the arithmetic that ships.",
        formatter_class=_Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory holding the Fortran sources")
    sp.add_argument("--name", default="f77port",
                    help="library name without extension (default: f77port)")
    sp.add_argument("--output", metavar="FILE", help="exact .a path to write")
    sp.add_argument("--objdir", metavar="DIR",
                    help="where to put .o files (default: DIR/obj)")
    sp.add_argument("--asm-dir", metavar="DIR",
                    help="look for <stem>.new.x86.s here instead of beside the "
                         "source")
    _add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler",
                    help="Fortran compiler (default from config/gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags for non-verified sources")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping")
    sp.set_defaults(func=cmd_build_lib)

    # -- numeric ----------------------------------------------------------
    sp = sub.add_parser(
        "numeric",
        help="call the routine with generated inputs and diff the numbers",
        description="Generate a Fortran driver from the routine's declarations, "
                    "call it with a fixed set of inputs that exercises its "
                    "branches, and compare the printed results. A number that "
                    "matches is conclusive in a way an instruction-mix "
                    "comparison is not: two compilers can emit different "
                    "arithmetic sequences and still be bit-identical.",
        formatter_class=_Formatter)
    sp.add_argument("source", metavar="ROUTINE.F",
                    help="Fortran source containing the routine to probe")
    sp.add_argument("stem", nargs="?", metavar="NAME",
                    help="set name, as in 'analyze DIR NAME': DIR/NAME.sparc.f "
                         "is used as the source when this is given")
    sp.add_argument("--name", metavar="ROUTINE",
                    help="routine to probe, if the file has more than one "
                         "(default: the first SUBROUTINE/FUNCTION found)")
    sp.add_argument("--cases", type=int, default=0, metavar="N",
                    help="number of input cases (default: enough to cover the "
                         "cross-product of the real and integer inputs, which "
                         "is what reaches every branch)")
    sp.add_argument("--compiler", help="Fortran compiler (default gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags")
    sp.add_argument("--dump-driver", action="store_true",
                    help="write the generated driver next to the source and "
                         "exit; the name is derived automatically, so no "
                         "redirect is needed")
    sp.add_argument("-o", "--output", metavar="FILE",
                    help="override the automatic driver path")
    sp.add_argument("--print-driver", action="store_true",
                    help="print the driver to stdout as well as writing it")
    sp.add_argument("--reference", metavar="FILE", nargs="?",
                    const="", default=None,
                    help="a saved probe output from the SPARC machine; with no "
                         "value, the automatic name NAME.numprobe.sparc.txt "
                         "beside the source is used")
    sp.add_argument("--json", action="store_true",
                    help="print the result as JSON")
    sp.set_defaults(func=cmd_numeric)

    # -- improve ----------------------------------------------------------
    sp = sub.add_parser(
        "improve",
        help="one command: find the set, compare, normalize, report, probe",
        description="The whole chain for one routine. Locates the set in DIR "
                    "from NAME, compiles and compares, writes "
                    "NAME.new.x86.s, reports the numeric deviation when a "
                    "reference exists, and says what to run next. Equivalent "
                    "to analyze plus the staging build-lib needs, with the "
                    "filenames worked out for you.",
        formatter_class=_Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory holding the set")
    sp.add_argument("name", metavar="NAME", nargs="?",
                    help="set name, as in NAME.sparc.s / NAME.x86.s; omit to "
                         "operate on every Fortran source in DIR")
    _add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler", help="Fortran compiler (default gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags, passed to the x86 build "
                         "verbatim -- this is where gfortran-only flags go "
                         "(-fno-omit-frame-pointer), since --sun is the Sun "
                         "flag list and drops anything Sun f77 does not know")
    sp.add_argument("--rebuild-x86", action="store_true",
                    help="regenerate NAME.x86.s from NAME.x86.f/.F with the "
                         "current flags instead of reusing the existing "
                         "listing; without this a flag change has no effect "
                         "on the x86 side")
    sp.add_argument("--level", choices=("safe", "aggressive", "experimental"),
                    default="safe",
                    help="normalization intensity, like -O levels: 'safe' "
                         "(default) splits FMAs and inserts the MXCSR guard; "
                         "'aggressive' also redirects libm calls to the "
                         "Sun-compatible shims, trading bit-identity for "
                         "behavioural identity -- confirm with 'f77port "
                         "numeric'")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping")
    sp.add_argument("--cases", type=int, default=0, metavar="N",
                    help="numeric probe cases (default: cover the cross-product)")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=cmd_improve)
    sp.set_defaults(pair_sun_flags=None)

    # -- verify -----------------------------------------------------------
    sp = sub.add_parser(
        "verify",
        help="check that a built .a actually contains the normalized assembly",
        description="Read the archive and count MXCSR guards in each member. "
                    "Normalization inserts stmxcsr at entry and ldmxcsr before "
                    "every return; a plain gfortran compile of the same "
                    "Fortran emits neither. So a non-zero count that matches "
                    "the assembly means the object came from the assembly, and "
                    "a zero count means it came from the Fortran -- the silent "
                    "fallback build-lib takes when NAME.new.x86.s is missing "
                    "or stale.",
        formatter_class=_Formatter)
    sp.add_argument("asm", metavar="ASM",
                    help="the normalized listing, e.g. NAME.new.x86.s")
    sp.add_argument("lib", metavar="LIB",
                    help="the archive to check, e.g. libtrouble.a")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=cmd_verify)

    # make -v/--verbose work after the subcommand too
    for name, sub_parser in sub.choices.items():
        if sub_parser is None:
            continue
        if not any(a.dest == "verbose" for a in sub_parser._actions):
            sub_parser.add_argument("-v", "--verbose", action="store_true",
                                    help="explain where settings came from")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    # propagate the global -v to subcommands that look at args.verbose
    if not hasattr(args, "verbose"):
        args.verbose = False
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print(f"\n{PROG}: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())