"""``f77port numeric`` -- probe a routine and diff the numbers."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile

from .. import numeric as num_mod
from . import PROG, Formatter, stem_of

NAME = "numeric"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "numeric",
        help="call the routine with generated inputs and diff the numbers",
        description="Generate a Fortran driver from the routine's "
                    "declarations, call it with a fixed set of inputs that "
                    "exercises its branches, and compare the printed results. "
                    "A number that matches is conclusive in a way an "
                    "instruction-mix comparison is not: two compilers can "
                    "emit different arithmetic sequences and still be "
                    "bit-identical.",
        formatter_class=Formatter)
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
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Probe a routine with generated inputs and diff the numbers."""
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
    # the input: NAME.sparc.f -> NAME.numprobe.f and
    # NAME.numprobe.sparc.txt.
    stem = args.stem or stem_of(src)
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
