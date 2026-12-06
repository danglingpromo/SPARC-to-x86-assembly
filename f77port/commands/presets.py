"""``f77port presets`` -- list the known Sun WorkShop compiler presets."""

from __future__ import annotations

import argparse

from .. import config as config_mod, flags as flags_mod
from . import Formatter

NAME = "presets"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "presets", help="list known Sun WorkShop compiler presets",
        description="Known Sun WorkShop / Forte f77 build configurations and "
                    "the gfortran flags they translate to.",
        formatter_class=Formatter)
    sp.set_defaults(func=run)


def run(_args: argparse.Namespace) -> int:
    print("known Sun WorkShop f77 presets:\n")
    for name, p in config_mod.PRESETS.items():
        print(f"  {name:<12} {' '.join(p['sun_flags'])}")
        print(f"  {'':<12} {p['note']}")
        gf = flags_mod.translate(p["sun_flags"])
        print(f"  {'':<12} -> {' '.join(gf.gfortran_flags)}\n")
    print("use with:  f77port init --preset <name>")
    return 0
