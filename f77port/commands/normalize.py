"""``f77port normalize`` -- rewrite x86 assembly for SPARC rounding."""

from __future__ import annotations

import argparse
import pathlib
import sys

from .. import normalize as norm_mod
from . import PROG, Formatter, read

NAME = "normalize"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "normalize", help="rewrite x86 assembly for SPARC rounding",
        description="Split FMA into mul+add, insert an MXCSR guard, optionally "
                    "redirect transcendentals. Refuses to write on any "
                    "residual variance op.",
        formatter_class=Formatter)
    sp.add_argument("input", metavar="X86.S", help="x86-64 assembly to rewrite")
    sp.add_argument("-o", "--output", metavar="OUT.S",
                    help="output path (default <input>.new.x86.s)")
    sp.add_argument("--no-fma", action="store_true", help="do not split FMAs")
    sp.add_argument("--no-guard", action="store_true",
                    help="do not insert MXCSR guard")
    sp.add_argument("--no-verify", action="store_true",
                    help="skip the verify gate")
    sp.add_argument("--shims", action="store_true",
                    help="redirect exp/log/sin/... to __f77port_* shims")
    sp.add_argument("--verify-partial", action="store_true",
                    help="print a PASS line on success")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    if not pathlib.Path(args.input).is_file():
        print(f"{PROG}: file not found: {args.input}", file=sys.stderr)
        return 2
    res = norm_mod.normalize(
        read(args.input),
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
        print(f"{PROG}: verification gate failed; output NOT written:",
              file=sys.stderr)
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
