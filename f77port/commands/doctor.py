"""``f77port doctor`` -- check that the local toolchain can run a port."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from .. import __version__, config as config_mod
from . import PROG, Formatter

NAME = "doctor"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "doctor", help="check the local toolchain is ready",
        description="Verify gfortran/gcc exist, accept the audit flags, and "
                    "that the project config is valid.",
        formatter_class=Formatter)
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    ok = True
    print(f"{PROG} {__version__}")
    print(f"  python      : {sys.version.split()[0]} ({sys.executable})")

    for tool, required in (("gfortran", True), ("gcc", True),
                           ("ar", False), ("nm", False)):
        path = shutil.which(tool)
        if path:
            print(f"  {tool:<11} : {path}")
        else:
            mark = "MISSING" if required else "missing (optional)"
            print(f"  {tool:<11} : {mark}")
            if required:
                ok = False

    gf = shutil.which("gfortran")
    if gf:
        out = subprocess.run([gf, "--version"],
                             capture_output=True, text=True).stdout
        print(f"  gfortran ver: {out.splitlines()[0] if out else '?'}")
        # check that the audit flags are actually accepted
        probe = subprocess.run(
            [gf, "-O1", "-ffp-contract=off", "-mfpmath=sse", "-march=x86-64",
             "-std=legacy", "-x", "f77", "-c", "-o", "/dev/null", "-"],
            input="      program t\n      end\n",
            capture_output=True, text=True)
        print(f"  audit flags : "
              f"{'accepted' if probe.returncode == 0 else 'REJECTED'}")
        if probe.returncode != 0:
            print("    " + probe.stderr.strip().splitlines()[0],
                  file=sys.stderr)
            ok = False

    cfgpath = config_mod.find_config(".")
    if cfgpath:
        print(f"  config      : {cfgpath}")
        try:
            cfg = config_mod.validate(config_mod.load_config(cfgpath))
            print(f"    sun_flags : {' '.join(cfg['sun_flags'])}")
            print(f"    sparc     : {cfg['sparc_mode']} "
                  f"({cfg['sparc_bits']}-bit)")
        except config_mod.ConfigError as exc:
            print(f"    INVALID: {exc}", file=sys.stderr)
            ok = False
    else:
        print(f"  config      : none found (run '{PROG} init')")

    print()
    print("doctor: " + ("OK, ready to port" if ok
                        else "problems found (see above)"))
    return 0 if ok else 1
