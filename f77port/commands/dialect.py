"""``f77port dialect`` -- say whether a listing is SPARC or x86-64."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .. import asmparse, detect
from . import PROG, Formatter, read

NAME = "dialect"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "dialect",
        help="say whether a listing is SPARC or x86-64",
        description="Read one listing and name its dialect. Registers decide "
                    "it, not mnemonics: the classifier's SPARC table only "
                    "names the operations it cares about, so most SPARC "
                    "mnemonics fall through to INT and an x86 listing "
                    "'parses' as SPARC without complaint. %g/%o/%l/%i/%f and "
                    "%sp/%fp cannot be confused with %r*/%e*/%xmm/%ymm/%st.",
        formatter_class=Formatter)
    sp.add_argument("listing", metavar="FILE",
                    help="assembly or disassembly to identify")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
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
    path = pathlib.Path(args.listing)
    if not path.is_file():
        print(f"{PROG}: file not found: {path}", file=sys.stderr)
        return 2

    text = read(str(path))
    if not text.strip():
        print(f"{PROG}: empty file: {path}", file=sys.stderr)
        return 2

    # A build log or an object file is not a listing at all. Saying "x86" for
    # an ELF object would be worse than useless: it is a confident answer to a
    # question the file cannot answer.
    if detect.looks_like_binary(asmparse.parse(text, asmparse.X86), text):
        print(f"{path.name}: not a listing (binary)")
        return 2
    lines = asmparse.parse(text, asmparse.SPARC)
    if detect.looks_like_build_log(lines):
        print(f"{path.name}: not a listing (build log)")
        return 2
    if detect.looks_like_fortran(lines):
        print(f"{path.name}: not a listing (Fortran source)")
        return 2

    dialect = detect.dialect_of(lines)
    if not dialect:
        print(f"{path.name}: unknown -- no SPARC or x86-64 registers found")
        return 2

    # Count the registers that decided it, so the answer is checkable rather
    # than an assertion the reader has to take on faith.
    sparc_regs, x86_regs = detect.count_registers(lines)

    if args.json:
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
