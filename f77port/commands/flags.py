"""``f77port flags`` -- translate Sun f77 flags to gfortran flags."""

from __future__ import annotations

import argparse
import json

from .. import flags as flags_mod
from . import Formatter, resolve_config

NAME = "flags"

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


def register(sub: argparse._SubParsersAction) -> None:
    from . import add_sun_source_opts

    sp = sub.add_parser(
        "flags", help="translate Sun f77 flags to gfortran flags",
        description="Show the closest gfortran flag set for a Sun f77 flag "
                    "list.",
        formatter_class=Formatter)
    sp.add_argument("sun_flags", nargs="*", metavar="FLAG",
                    help="Sun f77 flags (put -- before them: flags -- -g -O)")
    add_sun_source_opts(sp, long_form=True)
    sp.add_argument("--fast", action="store_true",
                    help="emit a performance mapping (-O2 -march=native) "
                         "instead of the audit set")
    sp.add_argument("--audit-summary", action="store_true",
                    help="print why each audit flag is present")
    sp.add_argument("--json", action="store_true",
                    help="print the mapping as JSON on stdout")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    cfg = resolve_config(args)
    if cfg is None:
        return 5
    tr = flags_mod.translate(cfg["sun_flags"], audit=not args.fast)

    if args.json:
        # --json means "the document is the whole of stdout". The human report
        # goes to stderr so the output stays parseable.
        print(json.dumps({
            "sun_flags": list(cfg["sun_flags"]),
            "gfortran_flags": list(tr.gfortran_flags),
            "sparc_mode": cfg["sparc_mode"],
            "sparc_bits": cfg["sparc_bits"],
            "warnings": list(tr.warnings),
            "errors": list(tr.errors),
        }, indent=2))
        return 1 if tr.errors else 0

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
