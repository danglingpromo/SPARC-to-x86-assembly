"""``f77port improve`` -- the whole chain for one routine, or a whole directory."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .. import numeric as num_mod, sets as sets_mod
from . import PROG, Formatter, add_sun_source_opts, resolve_config
from .analyze import analysis_dict

NAME = "improve"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "improve",
        help="one command: find the set, compare, normalize, report, probe",
        description="The whole chain for one routine. Locates the set in DIR "
                    "from NAME, compiles and compares, writes "
                    "NAME.new.x86.s, reports the numeric deviation when a "
                    "reference exists, and says what to run next. Equivalent "
                    "to analyze plus the staging build-lib needs, with the "
                    "filenames worked out for you.",
        formatter_class=Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory holding the set")
    sp.add_argument("name", metavar="NAME", nargs="?",
                    help="set name, as in NAME.sparc.s / NAME.x86.s; omit to "
                         "operate on every Fortran source in DIR")
    add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler", help="Fortran compiler (default gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags, passed to the x86 build "
                         "verbatim -- this is where gfortran-only flags go "
                         "(-fno-omit-frame-pointer), since --sun is the Sun "
                         "flag list and drops anything Sun f77 does not know")
    sp.add_argument("--rebuild-x86", action="store_true",
                    help="regenerate NAME.x86.s from NAME.x86.f/.F with the "
                         "current flags instead of reusing the existing "
                         "listing; without this a flag change has no effect "
                         "on the x86 side")
    sp.add_argument("--level", choices=("safe", "aggressive", "experimental"),
                    default="safe",
                    help="normalization intensity, like -O levels: 'safe' "
                         "(default) splits FMAs and inserts the MXCSR guard; "
                         "'aggressive' also redirects libm calls to the "
                         "Sun-compatible shims, trading bit-identity for "
                         "behavioural identity -- confirm with 'f77port "
                         "numeric'")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping")
    sp.add_argument("--cases", type=int, default=0, metavar="N",
                    help="numeric probe cases (default: cover the cross-product)")
    sp.add_argument("--json", action="store_true", help="print JSON at the end")
    sp.set_defaults(func=run)
    sp.set_defaults(pair_sun_flags=None)


def _improve_one(directory: pathlib.Path, name: str, cfg: dict,
                 compiler_name: str, args: argparse.Namespace) -> int:
    """The chain for a single set. Returns the exit code."""
    print(f"=== {name} ===")
    try:
        res = sets_mod.analyze(
            directory, name, compiler=compiler_name,
            sun_flags=cfg["sun_flags"],
            extra_flags=(cfg.get("extra_compiler_flags") or [])
            + (args.extra or []),
            # getattr: a caller that builds its own Namespace (the tests do)
            # has no reason to know about a flag added later, and a missing
            # attribute should mean "off", not an AttributeError.
            rebuild_x86=getattr(args, "rebuild_x86", False),
            level=getattr(args, "level", "safe"),
            write=True)
    except sets_mod.SetError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    print(sets_mod.render(res))

    # analyze writes NAME.new.x86.s, which is also the name build-lib reads,
    # so there is nothing to stage and no second copy to drift. Keeping a
    # second copy under a second name meant one of them could go stale and be
    # built by mistake.
    staged = res.new_asm

    num_res = None
    src = res.files.sparc_source
    if src is not None:
        ref = num_mod.reference_for(src)
        if ref.is_file():
            num_res = num_mod.check(src, ref, compiler_name,
                                    cases=args.cases)
        if num_res is not None:
            print()
            print(num_mod.format_result(num_res))
        else:
            print()
            print(f"numeric   : not checked -- no reference at {ref.name}")
            print(f"            make one with: f77port numeric "
                  f"{directory} {name} --dump-driver")

    print()
    if res.ok:
        print(f"verdict   : PASS"
              + ("" if num_res is None
                 else ("  numeric match" if num_res.ok
                      else "  BUT numeric differs")))
        if staged is not None:
            print(f"verified  : {staged}")
            print()
            print("next:")
            print(f"  uv run f77port build-lib {directory} "
                  f"--sun=\"{' '.join(cfg['sun_flags'])}\" --name yourlib")
            print(f"  (build-lib prefers {staged.name} over recompiling the "
                  f"Fortran)")
    else:
        # The problems were already listed in the report above; repeating them
        # here doubled the text the user has to read and retype on failure.
        print("verdict   : FAIL -- nothing was staged for the archive")

    if args.json:
        doc = analysis_dict(res)
        doc["staged"] = str(staged) if staged else None
        if num_res is not None:
            doc["numeric"] = {
                "match": num_res.ok,
                "cases": num_res.cases,
                "worst_deviation": num_res.worst_deviation,
                "worst_deviation_pct": num_res.worst_deviation * 100,
            }
        print()
        print(json.dumps(doc, indent=2))

    # A variance leak or a bad input fails. A numeric difference fails too --
    # it is the accuracy measure, and reporting PASS on differing numbers is
    # the contradiction this tool keeps having to unlearn.
    if not res.ok:
        return 2
    if num_res is not None and not num_res.ok:
        return 3
    return 0


def run(args: argparse.Namespace) -> int:
    """The whole chain for one routine, with every filename derived.

    Deliberately one command rather than four. The steps have an order that
    matters -- compare before normalizing, normalize before assembling, probe
    before believing the ratios -- and making the user remember it meant the
    accuracy check was the one that got skipped.
    """
    directory = pathlib.Path(args.directory)
    name = args.name
    if not directory.is_dir():
        print(f"{PROG}: not a directory: {directory}", file=sys.stderr)
        return 2

    cfg = resolve_config(args)
    if cfg is None:
        return 5
    compiler_name = args.compiler or cfg.get("compiler", "gfortran")

    # No NAME means the whole directory: a real archive dir has many routines
    # and the Makefile compiles all of them. Naming each one was a shell loop
    # the user had to write, and a routine they forgot kept the plain build.
    if name is None:
        try:
            sets_found = sets_mod.discover_all(directory)
        except sets_mod.SetError as exc:
            print(f"{PROG}: {exc}", file=sys.stderr)
            return 2
        worst = 0
        for files in sets_found:
            code = _improve_one(files.directory, files.name, cfg,
                                compiler_name, args)
            worst = max(worst, code)
        return worst

    return _improve_one(directory, name, cfg, compiler_name, args)
