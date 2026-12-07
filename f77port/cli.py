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
graph     map Fortran/C call chains across a tree and the libs it links
trace     rank the source files most likely to explain a wrong result

Each subcommand lives in ``f77port.commands`` and registers its own parser.
This module owns only the top-level parser, the registry walk and ``main``.
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .commands import COMMANDS, Formatter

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

  # which files could explain a wrong result? map the tree, then trace it
  f77port graph ./src -o callgraph.yaml --html graph.html
  f77port trace ./src cases/run17.dat

exit codes:
  0 success        1 tool/compile failure   2 file not found / bad strict result
  3 unsupported instruction                4 verification gate refused
  5 configuration error

the Sun f77 flag list is resolved in this order (first hit wins):
  --sun=... / positional  >  $F77PORT_SUN_FLAGS  >  .f77port.json  >  prompt
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        formatter_class=Formatter,
        description="Offline Sun f77 / SPARC -> x86-64 gfortran porting "
                    "helper.\nFinds and fixes Fortran files whose FP results "
                    "drift in the port.",
        epilog=EPILOG)
    p.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="explain where settings came from")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    # Every command module registers its own parser. Adding a command is one
    # new module in f77port/commands plus one entry in its COMMANDS table.
    for mod in COMMANDS.values():
        mod.register(sub)  # type: ignore[attr-defined]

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
