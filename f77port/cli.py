"""Command line interface for f77port.

Subcommands
-----------
flags     translate Sun f77 flags to gfortran flags
compare   compare a SPARC listing against an x86-64 listing
normalize rewrite an x86-64 listing to reproduce SPARC rounding
pair      compile foo.f with mapped flags, compare against foo.sparc.s,
          normalize, and print a report (the day-to-day entry point)
"""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys

from . import __version__, flags as flags_mod, compare, normalize as norm_mod


def _read(path: str) -> str:
    return pathlib.Path(path).read_text(errors="replace")


# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------


def cmd_flags(args: argparse.Namespace) -> int:
    sun = list(args.sun_flags or [])
    # Users commonly pass "-g -O -KPIC -DSYSV" without a "--" separator; argparse
    # chokes on unknown "-" tokens, so also accept a single comma/space string.
    for extra in getattr(args, "flag_string", []) or []:
        for tok in extra.replace(",", " ").split():
            if tok:
                sun.append(tok)
    tr = flags_mod.translate(sun, audit=not args.fast)
    print("gfortran flags:")
    print("  " + tr.render())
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


# ---------------------------------------------------------------------------
# compare
# ---------------------------------------------------------------------------


def cmd_compare(args: argparse.Namespace) -> int:
    rep = compare.build_report(_read(args.sparc), _read(args.x86))
    print(rep.render())
    ok = rep.ratios.ok and rep.leaks.clean
    return 0 if ok or not args.strict else 2


# ---------------------------------------------------------------------------
# normalize
# ---------------------------------------------------------------------------


def cmd_normalize(args: argparse.Namespace) -> int:
    src = _read(args.input)
    res = norm_mod.normalize(
        src,
        expand_fmas=not args.no_fma,
        add_guard=not args.no_guard,
        shim_calls=args.shims,
        check=not args.no_verify,
    )
    if res.unsupported:
        print(f"UNSUPPORTED: {res.unsupported}", file=sys.stderr)
        return 3
    if res.verify is not None and not res.verify.ok:
        print("verification failed; output NOT written:", file=sys.stderr)
        for p in res.verify.problems:
            print(f"  - {p}", file=sys.stderr)
        return 4

    out = args.output or args.input.replace(".s", ".f77port.s")
    pathlib.Path(out).write_text(res.text)
    print(f"wrote {out}")
    if res.guard:
        print(f"  MXCSR guards: {res.guard.guards_inserted} "
              f"(restores {res.guard.restore_inserted})")
        for nline in res.guard.notes:
            print(f"  note: {nline}")
    if res.shims:
        print(f"  shim calls rewritten: {res.shims.rewritten}")
    if args.verify_partial:
        print("  verification: PASS")
    return 0


# ---------------------------------------------------------------------------
# pair
# ---------------------------------------------------------------------------


def cmd_pair(args: argparse.Namespace) -> int:
    src_path = pathlib.Path(args.source)
    if not src_path.exists():
        print(f"source not found: {src_path}", file=sys.stderr)
        return 2
    sparc_asm = pathlib.Path(args.sparc_asm)
    if not sparc_asm.exists():
        print(f"SPARC assembly not found: {sparc_asm}", file=sys.stderr)
        return 2
    compiler = shutil.which(args.compiler)
    if compiler is None:
        print(f"compiler not found: {args.compiler}", file=sys.stderr)
        return 2

    tr = flags_mod.translate(args.sun_flags, audit=not args.fast)
    if tr.warnings and args.verbose:
        for w in tr.warnings:
            print(f"! {w}", file=sys.stderr)

    out_asm = pathlib.Path(args.out_asm or (src_path.stem + ".x86.s"))
    cmd = [compiler, *tr.gfortran_flags, "-S", str(src_path), "-o", str(out_asm)]
    if args.extra:
        cmd[1:1] = args.extra
    print("compiling:", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        print("compile failed", file=sys.stderr)
        return 1
    if proc.stderr.strip() and args.verbose:
        print(proc.stderr, file=sys.stderr)

    rep = compare.build_report(sparc_asm.read_text(), out_asm.read_text())
    print(rep.render())

    x86_text = out_asm.read_text()
    res = norm_mod.normalize(x86_text, expand_fmas=not args.no_fma,
                             add_guard=not args.no_guard,
                             shim_calls=args.shims,
                             check=not args.no_verify)
    if res.unsupported:
        print(f"\nNORMALIZE UNSUPPORTED: {res.unsupported}", file=sys.stderr)
        return 3
    if res.verify is not None and not res.verify.ok:
        print("\nverification failed; normalized output NOT written:", file=sys.stderr)
        for p in res.verify.problems:
            print(f"  - {p}", file=sys.stderr)
        return 4
    norm_out = pathlib.Path(args.out_normalized or (src_path.stem + ".f77port.s"))
    norm_out.write_text(res.text)
    print(f"\nnormalized assembly written to {norm_out}")

    if args.compile:
        obj = norm_out.with_suffix(".o")
        cc = shutil.which("gcc")
        if cc is None:
            print("gcc not found; cannot compile normalized output", file=sys.stderr)
            return 2
        cproc = subprocess.run([cc, "-c", "-g", str(norm_out), "-o", str(obj)],
                               capture_output=True, text=True)
        if cproc.returncode != 0:
            print(cproc.stderr, file=sys.stderr)
            print("assembling normalized output failed", file=sys.stderr)
            return 1
        print(f"object written to {obj}")
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="f77port",
        description="Offline Sun f77/SPARC -> x86-64 gfortran porting helper.")
    p.add_argument("--version", action="version", version=f"f77port {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    fp = sub.add_parser("flags", help="translate Sun f77 flags to gfortran flags")
    fp.add_argument("sun_flags", nargs="*", help="Sun f77 flags (use -- before them)")
    fp.add_argument("--sun", dest="flag_string", action="append",
                    help='Sun flags as one quoted string, e.g. --sun="-g -O -KPIC -DSYSV" '
                         '(easiest way to avoid argparse eating the leading dashes)')
    fp.add_argument("--fast", action="store_true",
                    help="emit a performance mapping instead of the audit set")
    fp.set_defaults(func=cmd_flags)

    cp = sub.add_parser("compare", help="compare SPARC vs x86 assembly")
    cp.add_argument("sparc", help="SPARC assembly file")
    cp.add_argument("x86", help="x86-64 assembly file")
    cp.add_argument("--strict", action="store_true",
                    help="exit non-zero if ratios or leaks fail")
    cp.set_defaults(func=cmd_compare)

    np = sub.add_parser("normalize", help="rewrite x86 assembly for SPARC behaviour")
    np.add_argument("input", help="x86-64 assembly file")
    np.add_argument("-o", "--output", help="output file (default *.f77port.s)")
    np.add_argument("--no-fma", action="store_true", help="do not expand FMAs")
    np.add_argument("--no-guard", action="store_true", help="do not insert MXCSR guard")
    np.add_argument("--no-verify", action="store_true", help="skip the verify gate")
    np.add_argument("--verify-partial", action="store_true",
                    help="print a confirmation line on pass")
    np.add_argument("--shims", action="store_true",
                    help="redirect transcendentals to __f77port_* shims")
    np.set_defaults(func=cmd_normalize)

    pp = sub.add_parser("pair", help="compile source, compare vs SPARC, normalize")
    pp.add_argument("source", help="Fortran source file (foo.f)")
    pp.add_argument("sparc_asm", help="reference SPARC assembly (foo.sparc.s)")
    pp.add_argument("--sun-flags", nargs="*", default=["-g", "-O", "-KPIC", "-DSYSV"])
    pp.add_argument("--fast", action="store_true")
    pp.add_argument("--compiler", default="gfortran")
    pp.add_argument("--out-asm", help="path for the compiled x86 assembly")
    pp.add_argument("--out-normalized", help="path for the normalized assembly")
    pp.add_argument("--extra", nargs="*", help="extra compiler flags")
    pp.add_argument("--no-fma", action="store_true")
    pp.add_argument("--no-guard", action="store_true")
    pp.add_argument("--no-verify", action="store_true")
    pp.add_argument("--shims", action="store_true")
    pp.add_argument("--compile", action="store_true",
                    help="also assemble the normalized output with gcc")
    pp.add_argument("-v", "--verbose", action="store_true")
    pp.set_defaults(func=cmd_pair)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())