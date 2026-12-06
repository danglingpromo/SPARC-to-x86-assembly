"""``f77port pair`` -- compile, compare and normalize one source file."""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys

from .. import compare, flags as flags_mod, normalize as norm_mod
from . import (PROG, Formatter, add_sun_source_opts, resolve_config)

NAME = "pair"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "pair", help="compile a source file, compare vs SPARC, normalize",
        description="The main entry point. Compiles foo.f with the mapped "
                    "flags, compares the result against foo.sparc.s, then "
                    "rewrites the x86 assembly so it reproduces SPARC "
                    "rounding.",
        formatter_class=Formatter)
    sp.add_argument("source", metavar="SOURCE", help="Fortran source (foo.f)")
    sp.add_argument("sparc_asm", metavar="SPARC.S",
                    help="reference SPARC assembly (foo.sparc.s)")
    add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--sun-flags", dest="pair_sun_flags", nargs="*",
                    metavar="FLAG",
                    help="Sun f77 flags (legacy form; prefer --sun)")
    sp.add_argument("--compiler",
                    help="Fortran compiler (default from config/gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags inserted before -S")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping (after validation)")
    sp.add_argument("--out-asm", metavar="FILE",
                    help="path for the compiled x86 asm")
    sp.add_argument("--out-normalized", metavar="FILE",
                    help="path for the normalized asm")
    sp.add_argument("--no-fma", action="store_true")
    sp.add_argument("--no-guard", action="store_true")
    sp.add_argument("--no-verify", action="store_true")
    sp.add_argument("--shims", action="store_true")
    sp.add_argument("--compile", action="store_true",
                    help="also assemble the normalized output with gcc")
    sp.set_defaults(func=run)


def _report_numeric(src_path: pathlib.Path, cfg: dict, compiler_name: str,
                    args: argparse.Namespace) -> None:
    """Run the numeric probe if a saved reference exists, and report it."""
    from .. import numeric as num_mod

    ref = num_mod.reference_for(src_path)
    if not ref.is_file():
        print(f"\nnumeric : not checked -- no reference at {ref.name}")
        print(f"          (run 'f77port numeric' on the target machine to "
              f"make one)")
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


def run(args: argparse.Namespace) -> int:
    src_path = pathlib.Path(args.source)
    if not src_path.is_file():
        print(f"{PROG}: source not found: {src_path}", file=sys.stderr)
        return 2
    sparc_asm = pathlib.Path(args.sparc_asm)
    if not sparc_asm.is_file():
        print(f"{PROG}: SPARC assembly not found: {sparc_asm}", file=sys.stderr)
        return 2

    cfg = resolve_config(args)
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
    cmd = [compiler, *extra, *tr.gfortran_flags, "-S", str(src_path),
           "-o", str(out_asm)]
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
        print(f"\n{PROG}: NORMALIZE UNSUPPORTED: {res.unsupported}",
              file=sys.stderr)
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
            print(f"{PROG}: assembling normalized output failed",
                  file=sys.stderr)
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
