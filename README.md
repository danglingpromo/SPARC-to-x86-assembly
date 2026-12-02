# f77-to-gfortran

**Porting complex Fortran + C software from UltraSPARC v9 / Solaris (Sun WorkShop
`f77`, SC4.2) to modern x86-64 Linux (`gfortran` + `gcc`, RHEL 8 class).**

This repo is both a **technical guide** and an **offline toolchain** that helps you
find and fix the Fortran files whose floating-point results drift when the code
moves from SPARC to x86.

## Start here

| Doc | What it covers |
|---|---|
| [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) | the numerics contract: what must be bit-identical, what may drift, and why |
| [`docs/ASM_WORKFLOW.md`](docs/ASM_WORKFLOW.md) | how to run the tools on one file at a time, and how to splice the result into the real build |
| [`PORTING_GUIDE.md`](PORTING_GUIDE.md) | the full phased porting playbook |
| [`FLAG_MAPPING.md`](FLAG_MAPPING.md) | Sun `f77`/`cc` → `gfortran`/`gcc` flag tables |
| [`ABI_AND_LINKAGE.md`](ABI_AND_LINKAGE.md) | name mangling, calling conventions, hidden char-length args, type sizes |
| [`SOLARIS_TRAPS.md`](SOLARIS_TRAPS.md) | 25 numbered Solaris/SPARC traps with detection greps and fixes |
| [`CHECKLISTS.md`](CHECKLISTS.md) | phase-by-phase acceptance criteria |
| [`PLAN.md`](PLAN.md) | the 16-step plan this toolchain implements |

## The toolchain (`f77port`)

Pure Python 3, **standard library only**, no network, no SPARC machine required.
It reads a SPARC `f77 -S` listing as the reference and an x86-64 `gfortran -S`
listing as the candidate.

```sh
# Translate the original build flags
python3 -m f77port flags --sun="-g -O -KPIC -DSYSV"

# Compare a SPARC reference against an x86 listing
python3 -m f77port compare foo.sparc.s foo.x86.s

# Rewrite an x86 listing so it reproduces SPARC rounding
python3 -m f77port normalize foo.x86.s -o foo.f77port.s

# All of the above for one file (compile foo.f, compare, normalize, assemble)
python3 -m f77port pair foo.f foo.sparc.s --compile

# Set-based: analyze ./cases/myTest.{sparc,x86}.{f,F,s} and write myTest.new.x86.s
python3 -m f77port analyze ./cases myTest --compile
```

What `normalize` does:

* splits fused multiply-add instructions back into separate `mul`+`add` (SPARC had no FMA),
* inserts an MXCSR guard (round-to-nearest, no flush-to-zero, restored on return),
* optionally routes transcendentals through `shims/sun_libm_shim.c`,
* **refuses to write output** if any variance op survives (it never guesses).

What `compare` reports:

* per-class FP operation counts (SPARC vs x86),
* the inferred unroll factor,
* an unroll-invariant ratio check,
* a hard "variance leak" check (FMA / x87 / packed / inline-transcendental must be absent on x86),
* the same analysis restricted to the dominant loop body.

## Layout

```
f77port/          the tool (flags, asmparse, opclass, compare, normalize, cli)
shims/            sun_libm_shim.c - transcendental wrappers + Makefile
tests/            unittest suite (stdlib) + synthetic SPARC/x86 fixtures
docs/             FLOATING_POINT.md, ASM_WORKFLOW.md
```

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

## Scope

* Fortran 77 (plus Sun extensions compiled in F77 mode) and C, mixed linking.
* Target: x86-64 RHEL 8 class systems, `gfortran`/`gcc` 8.5 or newer.
* Non-goals: rewriting application logic, 32-bit targets, and a full SPARC p-code →
  x86 binary translator (a research project that is not needed to solve the numeric
  equivalence problem; see `PLAN.md`).