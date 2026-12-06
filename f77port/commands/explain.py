"""``f77port explain`` -- reference for operation classes and report reading."""

from __future__ import annotations

import argparse

from ..opclass import FP_CLASSES, VARIANCE_CLASSES
from . import Formatter

NAME = "explain"

_CLASS_DOC = {
    "fmul": "multiply",
    "fadd": "add",
    "fsub": "subtract",
    "fdiv": "divide",
    "fsqrt": "square root (correctly rounded on both ISAs)",
    "fcom": "compare / min / max",
    "fcvt": "int<->float conversion",
    "fneg": "negate (bit exact)",
    "fabs": "absolute value (bit exact)",
    "fma": "fused multiply-add: ONE rounding instead of two -> variance source",
    "x87": "80-bit extended intermediate -> variance source",
    "packed": "packed/vector FP (VIS or SSE pd/ps) -> variance source",
    "transc_inline": "inline x87 transcendental -> variance source",
}


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "explain", help="explain operation classes and how to read a report",
        description="Reference for the FP operation classes and how to "
                    "interpret the ratio and leak checks.",
        formatter_class=Formatter)
    sp.set_defaults(func=run)


def run(_args: argparse.Namespace) -> int:
    print("""
FP operation classes
====================
The tool counts *semantic* floating-point operations, not raw instructions, so a
SPARC listing and an x86-64 listing are comparable.  Unrolling does not change
the ratios; it only changes absolute counts (reported as the unroll factor).

classes that must MATCH (rounding fingerprint):
""")
    for c in sorted(FP_CLASSES, key=lambda x: x.value):
        print(f"  {c.value:<9} {_CLASS_DOC.get(c.value, '')}")

    print("\nclasses that must be ABSENT on a faithful x86 build "
          "(variance sources):")
    for c in sorted(VARIANCE_CLASSES, key=lambda x: x.value):
        print(f"  {c.value:<9} {_CLASS_DOC.get(c.value, '')}")

    print("""
reading the ratio check
=======================
  OK                       both compilers perform the same FP operations.
                           Remaining deltas are rounding / libm only.
  classes only on SPARC    the x86 build computes LESS math  -> look for an
                           #ifdef branch, a removed loop, or an optimized-away
                           expression in the source.
  classes only on x86      the x86 build computes MORE math  -> vectorised
                           reduction, inlined helper, or duplicated expression.
  a class share differs    a different expression is being evaluated.

reading the leak check
======================
  fma present      -> rebuild with -ffp-contract=off (audit set already does)
  x87 present      -> rebuild with -mfpmath=sse; audit long double / REAL*16
  packed present   -> rebuild with -fno-tree-vectorize; check -xvector was unused
  transc_inline    -> inline x87 transcendental; do not use -mfpmath=387

the numerics contract
=====================
  + - * / SQRT and conversions : bit-identical
  EXP/LOG/SIN/COS/POW (**)     : a few ulp (libm kernel difference) -> tolerance
  see docs/FLOATING_POINT.md for the full rationale.
""")
    return 0
