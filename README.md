# SPARC-to-x86-assembly

Make SPARC (Sun WorkShop `f77`) floating-point results reproducible on x86-64
after a port: find where the math diverged, and generate x86 assembly that rounds
the same way.

The SPARC `.s` file is the reference. It cannot be regenerated on the target
machine, so it is an input, not something the tool produces.

## Install

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
```

No third-party packages, no network. Needs `gfortran`/`gcc` only to compile and
assemble inside the tool.

## Set-based usage (the main path)

Put a matched set of files in a directory:

```
cases/
  myTest.sparc.s     <- required: SPARC reference (f77 -g -O -S)
  myTest.x86.f       <- x86 source (compiled here if myTest.x86.s is absent)
  myTest.x86.s       <- optional: used as-is if present
```

```sh
f77port analyze ./cases myTest --compile
```

Writes only new files, never overwrites inputs:

| Output | Meaning |
|---|---|
| `myTest.new.x86.s` | normalized assembly (FMA split, MXCSR guard) |
| `myTest.new.x86.o` | assembled object (`--compile`) |
| `myTest.new.x86.f` | source fix, only if one is needed |

Also accepted: `myTest.sparc.f`, `myTest.sparc.F`, `myTest.x86.F`, and a name
using `.new.x86` variants directly. Verdict is `PASS` when the x86 build performs
the same FP operations as the SPARC reference; on `FAIL` the problems are listed
and no object is written. `--dry-run` reports without writing. `--json` gives a
machine-readable summary.

## Single-file / inspection commands

```sh
f77port flags --sun="-g -O -KPIC -DSYSV"   # Sun flags -> gfortran audit flags
f77port compare a.sparc.s b.x86.s --strict  # ratios, leaks, loop body
f77port normalize b.x86.s -o b.new.x86.s    # rewrite for SPARC rounding
f77port pair foo.f foo.sparc.s --compile    # compile + compare + normalize
f77port doctor                              # is this machine ready?
f77port explain                             # what the report means
```

## What normalization changes

* **FMA split.** `vfmadd` becomes `mul` + `add`. SPARC has no FMA hardware, so the
  reference rounded twice per `a*b+c`; a contracted build rounds once and drifts.
* **MXCSR guard.** Round-to-nearest, FTZ/DAZ cleared, caller's control word
  restored on return. Covers leaf functions (no frame pointer) as well as framed
  ones.
* **Verify gate.** Any surviving FMA, x87 or packed operation aborts the run with
  the offending line -- it never guesses.

## Why the audit flags matter

`+ - * / SQRT` must be bit-identical to the SPARC reference; only transcendentals
(`exp`, `log`, `sin`, `pow`) may differ, by a few ulp. The mapped flag set
(`-ffp-contract=off -mfpmath=sse -fno-tree-vectorize -march=x86-64`) removes the
four things that break that: FMA contraction, 80-bit x87 intermediates, vector
reassociation, and FTZ. See [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md).

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -t .
```

107 tests, including runtime checks that compile, assemble and **execute** the
normalized code, and a 10,000-iteration drift suite that asserts the normalized
build is bit-identical to the two-rounding reference.

## Docs

* [`docs/ASM_WORKFLOW.md`](docs/ASM_WORKFLOW.md) -- working on one file, splicing
  objects into an existing build, reading the report.
* [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) -- the numerics contract and
  measured drift.
* [`PLAN.md`](PLAN.md) -- design rationale.