"""``f77port init`` -- create a .f77port.json project config."""

from __future__ import annotations

import argparse
import pathlib
import sys

from .. import config as config_mod, flags as flags_mod
from . import PROG, Formatter

NAME = "init"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "init", help="create a .f77port.json project config",
        description="Record how the SPARC reference was built. Everything the "
                    "tool must not guess lives in .f77port.json.",
        formatter_class=Formatter)
    sp.add_argument("--preset", metavar="NAME",
                    help=f"start from a known preset "
                         f"({', '.join(config_mod.PRESETS)})")
    sp.add_argument("--sun", metavar="FLAGS",
                    help='Sun f77 flags, e.g. --sun="-g -O -KPIC -DSYSV"')
    sp.add_argument("--sparc-mode", choices=config_mod.SPARC_MODES,
                    help="SPARC target mode (v8=32-bit, v9=64-bit)")
    sp.add_argument("--compiler", help="Fortran compiler to use (default gfortran)")
    sp.add_argument("--file", help=f"write to this path "
                                   f"(default {config_mod.CONFIG_NAME})")
    sp.add_argument("--force", action="store_true",
                    help="overwrite an existing file")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    target = pathlib.Path(args.file or config_mod.CONFIG_NAME)
    if target.exists() and not args.force:
        print(f"{PROG}: {target} already exists (use --force to overwrite)",
              file=sys.stderr)
        return 5

    if args.preset:
        if args.preset not in config_mod.PRESETS:
            print(f"{PROG}: unknown preset {args.preset!r}; known: "
                  f"{', '.join(config_mod.PRESETS)}", file=sys.stderr)
            return 5
        cfg = dict(config_mod.MINIMAL_CONFIG)
        cfg["sun_flags"] = list(config_mod.PRESETS[args.preset]["sun_flags"])
    elif args.sun:
        cfg = dict(config_mod.MINIMAL_CONFIG)
        cfg["sun_flags"] = [t for t in args.sun.replace(",", " ").split() if t]
    elif sys.stdin.isatty():
        cfg, _ = config_mod._interactive_prompt(config_mod.MINIMAL_CONFIG["sun_flags"])
    else:
        print(f"{PROG}: nothing to do; pass --preset or --sun, or run on a "
              f"terminal", file=sys.stderr)
        return 5

    # -xarch= in the flag list is the best evidence of word size; an explicit
    # --sparc-mode still wins over it.  MINIMAL_CONFIG carries a default mode,
    # so drop it first or the derivation would never run.
    explicit_mode = args.sparc_mode
    derived_mode = flags_mod.translate(cfg["sun_flags"]).sparc_mode
    cfg.pop("sparc_mode", None)
    cfg.pop("sparc_bits", None)
    if explicit_mode:
        cfg["sparc_mode"] = explicit_mode
    elif derived_mode is not None:
        cfg["sparc_mode"] = derived_mode
    else:
        cfg["sparc_mode"] = config_mod.MINIMAL_CONFIG["sparc_mode"]
    cfg["sparc_bits"] = 64 if cfg["sparc_mode"] == "v9" else 32
    if args.compiler:
        cfg["compiler"] = args.compiler

    try:
        cfg = config_mod.validate(cfg)
    except config_mod.ConfigError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 5

    config_mod.save_config(target, cfg)
    print(f"wrote {target}")
    print(f"  sun_flags   : {' '.join(cfg['sun_flags'])}")
    print(f"  sparc_mode  : {cfg['sparc_mode']} ({cfg['sparc_bits']}-bit)")
    print(f"  compiler    : {cfg['compiler']}")
    gf = flags_mod.translate(cfg["sun_flags"])
    print(f"  -> gfortran : {' '.join(gf.gfortran_flags)}")
    if gf.sparc_mode is not None and gf.sparc_mode != cfg["sparc_mode"]:
        print(f"  note        : {cfg['sun_flags'][0] if cfg['sun_flags'] else ''}"
              f"... -xarch says {gf.sparc_mode}; config says {cfg['sparc_mode']}")
    if gf.warnings:
        print("  warnings:")
        for w in gf.warnings:
            print(f"    ! {w}")
    return 0
