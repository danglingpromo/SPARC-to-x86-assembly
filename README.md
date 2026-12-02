# SPARC-to-x86-assembly

Make a Solaris 9 / UltraSPARC v9 build (Sun WorkShop `f77`) produce the same
floating-point results on x86-64. Takes the SPARC `.s` file as the reference,
compares an x86 build against it, and rewrites the x86 assembly so it rounds
identically.

**Hard constraint:** the SPARC `.s` is an *input*. It cannot be produced on the
target machine (no SPARC compiler). If it is missing, the tool prints the `f77`
command to run on the Solaris 9 box and stops.

---

## Quick start

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
```

Set-based, one command:

```sh
f77port analyze ./cases myTest --compile
```

Inputs in `./cases` (any subset; **`myTest.sparc.s` required**):

| File | Role |
|---|---|
| `myTest.sparc.s` | **required** — SPARC reference (`f77 -g -O -KPIC -DSYSV -xarch=v9 -S`) |
| `myTest.x86.f` / `.x86.F` | compiled here if `myTest.x86.s` is absent |
| `myTest.x86.s` | used as-is if present; never overwritten |
| `myTest.sparc.f` / `.sparc.F` | informational only |

Outputs (new files only; existing files are never modified):

| File | When |
|---|---|
| `myTest.new.x86.s` | normalized assembly, on PASS |
| `myTest.new.x86.o` | with `--compile` |

## Exit codes

`analyze` returns only 0, 2 or 5. Codes 3 and 4 come from `normalize`/`pair`.

| Code | Meaning | Agent action |
|---|---|---|
| 0 | PASS | splice `*.new.x86.o` into the build |
| 2 | FAIL (ratios/leaks), unsupported op, or file/set not found | read the `-- problems --` block |
| 3 | `normalize`/`pair`: unsupported instruction (no guess made) | compile with audit flags instead |
| 4 | `normalize`/`pair`: verification gate refused to write | do not use any output |
| 5 | configuration error (Sun flags unknown) | run `f77port init` |

## Rules for an agent

1. **Never invent the Sun flags.** Use `f77port init --preset solaris9` (or
   `--sun="-g -O -KPIC -DSYSV -xarch=v9"`), then let every command read
   `.f77port.json`.
2. **Trust the verdict.** `PASS` = arithmetic is bit-identical to the reference;
   only `exp/log/sin/pow` may differ by a few ulp. `FAIL` = do not splice.
3. **Never edit a `.sparc.s`.** It is the ground truth.
4. **Only write `*.new.x86.*`.** Never overwrite `.x86.s`, `.x86.f` or `.sparc.s`.
5. **Commit per concern** and keep the test suite green (see below).

## Other commands

```sh
f77port flags --sun="-g -O -KPIC -DSYSV -xarch=v9"  # sun flags -> gfortran audit flags
f77port compare a.sparc.s b.x86.s --strict  # ratios, leaks, loop body
f77port normalize b.x86.s -o b.new.x86.s    # rewrite one listing
f77port pair foo.f foo.sparc.s --compile    # single file end to end
f77port doctor                              # is this machine ready?
f77port explain                             # what a report means
```

## What normalization does

| Transformation | Reason |
|---|---|
| `vfmadd*` → `mul` + `add` | SPARC has no FMA; the reference rounded twice per `a*b+c` |
| MXCSR guard (frame- and leaf-relative slots) | force round-to-nearest, clear FTZ/DAZ, restore on return |
| verify gate | aborts on any surviving FMA / x87 / packed op |

## Why the audit flags matter

`+ - * / SQRT` must be bit-identical; only transcendentals may drift. The mapped
flag set removes all four causes of divergence: FMA contraction, 80-bit x87,
vector reassociation, FTZ. See [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md).

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -t .
```

113 tests. Runtime tests compile, assemble and **execute** the normalized code;
`tests/test_high_loop_drift.py` asserts the normalized build is bit-identical to a
two-rounding reference over 10,000 iterations.

## Docs

| File | Purpose |
|---|---|
| [`docs/MANUAL.md`](docs/MANUAL.md) | workflow, exit codes, source porting, flags, numerics, Fortran/C boundary |
| [`docs/ASM_WORKFLOW.md`](docs/ASM_WORKFLOW.md) | command reference, report interpretation, build splicing |
| [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) | numerics contract, measured drift |
| [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) | numerics contract, measured drift |