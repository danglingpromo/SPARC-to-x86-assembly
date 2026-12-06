"""``f77port verify`` -- prove an archive contains the verified assembly."""

from __future__ import annotations

import argparse
import json
import sys

from .. import verify as verify_mod
from . import PROG, Formatter

NAME = "verify"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "verify",
        help="check that a built .a actually contains the normalized assembly",
        description="Read the archive and count MXCSR guards in each member. "
                    "Normalization inserts stmxcsr at entry and ldmxcsr "
                    "before every return; a plain gfortran compile of the "
                    "same Fortran emits neither. So a non-zero count that "
                    "matches the assembly means the object came from the "
                    "assembly, and a zero count means it came from the "
                    "Fortran -- the silent fallback build-lib takes when "
                    "NAME.new.x86.s is missing or stale.",
        formatter_class=Formatter)
    sp.add_argument("asm", metavar="ASM",
                    help="the normalized listing, e.g. NAME.new.x86.s")
    sp.add_argument("lib", metavar="LIB",
                    help="the archive to check, e.g. libtrouble.a")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Check that the archive contains the guard the assembly inserts."""
    try:
        res = verify_mod.verify(args.asm, args.lib)
    except verify_mod.VerifyError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.json:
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
