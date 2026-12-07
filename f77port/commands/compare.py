"""``f77port compare`` -- compare a SPARC reference against an x86 listing."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .. import compare
from . import PROG, Formatter, read

NAME = "compare"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "compare", help="compare SPARC vs x86 assembly",
        description="Static analysis: op-class histograms, variance-leak "
                    "check, dominant loop body, and an unroll-invariant ratio "
                    "check.",
        formatter_class=Formatter)
    sp.add_argument("sparc", metavar="SPARC.S", help="SPARC reference assembly")
    sp.add_argument("x86", metavar="X86.S", help="x86-64 assembly to check")
    sp.add_argument("--strict", action="store_true",
                    help="exit 2 if ratios or leaks fail (for CI/Makefile use)")
    sp.add_argument("--json", action="store_true",
                    help="also print a JSON summary")
    sp.add_argument("--receipt", action="store_true",
                    help="print one short line instead of the full report "
                         "(for retyping by hand from another machine)")
    sp.add_argument("--fingerprint", action="store_true",
                    help="print a 28-hex-char code that encodes the whole "
                         "diagnosis; decode it with 'f77port decode'")
    sp.set_defaults(func=run)


def _report_dict(rep) -> dict:
    return {
        "sparc_fp_total": rep.sparc_hist.total_fp,
        "x86_fp_total": rep.x86_hist.total_fp,
        "unroll_factor": round(rep.ratios.unroll_factor, 4),
        "classes": {
            k: {"sparc": rep.ratios.sparc.get(k, 0),
                "x86": rep.ratios.x86.get(k, 0)}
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


def run(args: argparse.Namespace) -> int:
    for p in (args.sparc, args.x86):
        if not pathlib.Path(p).is_file():
            print(f"{PROG}: file not found: {p}", file=sys.stderr)
            return 2
    rep = compare.build_report(read(args.sparc), read(args.x86))
    if args.fingerprint:
        from .. import fingerprint as fp_mod
        print(fp_mod.encode(rep))
    elif args.receipt:
        # Prefer the set name ("foo") over the literal file name; fall back to
        # the stem so a plain "foo.s" still reads sensibly.
        base = pathlib.Path(args.sparc).name
        name = base.replace(".sparc.s", "")
        if name == base:
            name = pathlib.Path(args.sparc).stem
        print(rep.receipt(name))
    elif args.json:
        # --json means "the document is the whole of stdout". Printing the
        # human report first made the output unparseable, which defeats the
        # point of asking for JSON.
        print(json.dumps(_report_dict(rep), indent=2))
    else:
        print(rep.render())
    ok = rep.ratios.ok and rep.leaks.clean and not rep.empty
    if ok:
        return 0
    return 0 if not args.strict else 2
