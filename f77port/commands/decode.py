"""``f77port decode`` -- unpack a --fingerprint code back into a diagnosis."""

from __future__ import annotations

import argparse
import json
import sys

from .. import fingerprint as fp_mod
from . import PROG, Formatter

NAME = "decode"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "decode", help="unpack a --fingerprint code back into a diagnosis",
        description="The target machine is air-gapped: assembly cannot be "
                    "copied back, but a 28-hex-char code can be typed. This "
                    "turns that code back into the verdict, the leak classes "
                    "and the deviation that produced it.",
        formatter_class=Formatter)
    sp.add_argument("code", metavar="CODE",
                    help="fingerprint as printed by --fingerprint, e.g. "
                         "01E0-2514-413B-0000-0000-0000-9601")
    sp.add_argument("--json", action="store_true",
                    help="print the decoded dict")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Unpack a fingerprint code typed back from the air-gapped machine."""
    try:
        d = fp_mod.decode(args.code)
    except ValueError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(d, indent=2))
    else:
        print(fp_mod.describe(args.code))
    return 0 if d["verdict"] == "PASS" else 2
