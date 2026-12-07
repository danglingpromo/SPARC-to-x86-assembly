"""``f77port analyze`` -- set-based analysis of one routine."""

from __future__ import annotations

import argparse
import json
import sys

from .. import sets as sets_mod
from . import PROG, Formatter, add_sun_source_opts, resolve_config

NAME = "analyze"


def analysis_dict(res) -> dict:
    """JSON-serialisable summary of one analysis, shared with ``improve``."""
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


def numeric_for_set(res, args):
    """Run the numeric probe for an analyzed set, if a reference exists.

    Returns None when there is nothing to compare, which is reported as "not
    measured" rather than as a pass -- a routine that has never been through
    the numeric check has not been verified numerically.
    """
    from .. import numeric as num_mod

    src = res.files.sparc_source
    if src is None:
        return None
    ref = num_mod.reference_for(src)
    if not ref.is_file():
        return None
    cfg_compiler = getattr(args, "compiler", None) or "gfortran"
    return num_mod.check(src, ref, cfg_compiler, cases=0)


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "analyze",
        help="analyze a named file set: DIR + NAME -> "
             "NAME.{sparc,x86}.{f,F,s}",
        description="Locate every file in the set NAME.{sparc,x86}.{f,F,s} "
                    "inside DIR, compare NAME.sparc.s against the x86 "
                    "listing, and write NAME.new.x86.s (plus "
                    "NAME.new.x86.o with --compile). NAME.sparc.s is "
                    "required: the SPARC reference cannot be generated on this "
                    "machine. Existing files are never modified.",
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
        formatter_class=Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory containing the set's files")
    sp.add_argument("name", metavar="NAME",
                    help='set base name, e.g. "myTest"')
    add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler", metavar="EXE",
                    help="Fortran compiler for NAME.x86.f "
                         "(default: config/gfortran)")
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
    sp.add_argument("--json", action="store_true",
                    help="also print a JSON summary")
    sp.add_argument("--receipt", action="store_true",
                    help="print one short line instead of the full report "
                         "(for retyping by hand from another machine)")
    sp.add_argument("--fingerprint", action="store_true",
                    help="print a 28-hex-char code that encodes the whole "
                         "diagnosis; decode it with 'f77port decode'")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Analyze a named file set: <name>.{sparc,x86}.{f,F,s} in a directory."""
    import pathlib

    # Discover first: a missing set is a more useful error than a missing flag.
    try:
        sets_mod.discover(args.directory, args.name)
    except sets_mod.SetError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    cfg = resolve_config(args)
    if cfg is None:
        return 5

    try:
        res = sets_mod.analyze(
            args.directory,
            args.name,
            compiler=args.compiler or cfg.get("compiler", "gfortran"),
            sun_flags=cfg["sun_flags"],
            extra_flags=(cfg.get("extra_compiler_flags") or [])
            + (args.extra or []),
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
        from .. import fingerprint as fp_mod
        print(fp_mod.encode(res.report, res.verdict,
                            cands=len(getattr(res, "candidate_listings", ())),
                            no_compiler=getattr(res, "no_compiler", False)))
    elif args.receipt:
        print(sets_mod.receipt(res))
    elif not args.json:
        # --json means "the document is the whole of stdout". Printing the
        # human report first made the output unparseable, which defeats the
        # point of asking for JSON.
        print(sets_mod.render(res))

    # The numeric result, when a reference was saved from the target machine.
    # Printed after the report because it is the number that answers "is the
    # port correct?" -- the class shares above answer "did both compilers make
    # the same choices?", which is a different and much weaker question.
    from .. import numeric as num_mod
    num_res = numeric_for_set(res, args)
    if num_res is not None and not args.json:
        print()
        print(num_mod.format_result(num_res))
    if args.json:
        doc = analysis_dict(res)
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
