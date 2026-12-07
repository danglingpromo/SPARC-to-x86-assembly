# SPARC-to-x86-assembly

Make a Solaris 9 / UltraSPARC v9 build (Sun WorkShop `f77`) produce x86-64 results
that land as close to the original decimal values as the arithmetic allows.

Bit-identical is the *best* outcome and the tool aims for it, but it is not always
reachable: library calls (`exp`, `log`, `sin`, `pow`) use a different kernel on each
platform, and code you cannot change may always diverge. So the contract is
**closest achievable match**, measured in ulp, not a promise of exactness.

Takes the SPARC `.s` file as the reference, compares an x86 build against it, and
rewrites the x86 assembly to remove every divergence the compiler introduced.

**Hard constraint:** the SPARC `.s` is an *input*. It cannot be produced on the
target machine (no SPARC compiler). If it is missing, the tool prints the `f77`
command to run on the Solaris 9 box and stops.

---

## Quick start

With uv — pinned interpreter, isolated environment, nothing installed system-wide:

```sh
uv sync --frozen          # provisions 3.9 from .python-version, installs f77port
uv run f77port --version  # runs inside that environment
```

Without uv, using whatever python3 you already have:

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
```

`--frozen` means uv installs exactly what `uv.lock` records and resolves nothing
new, so it works offline once the interpreter is present. No runtime dependencies
exist, so the only thing uv fetches is the interpreter itself if it is missing.

Supported python: **>=3.8,<3.12**. Pinned at 3.9 because that is RHEL 8's newest
appstream package, so the target machine normally has it already. 3.12 is
excluded deliberately — the code runs on it, but this is unattended build
tooling and a major interpreter change is not accepted without a reason.

On a machine where you only want to run the tool and not install it:

```sh
PYTHONPATH=/path/to/SPARC-to-x86-assembly python3 -m f77port analyze . myTest \
    --receipt --sun="-g -O -KPIC -DSYSV"
```

### Running from your own case directory

`uv run` finds the project by looking at the current directory and its parents, so
it fails if you have `cd`'d somewhere else:

```
$ cd ~/cases && uv run f77port ...
error: Failed to spawn: `f77port`
  Caused by: No such file or directory (os error 2)
```

Point it at the project explicitly. `--project` sets where the environment comes
from while leaving the working directory alone, which is what you want because the
case directory is passed as `DIR`:

```sh
REPO=/path/to/SPARC-to-x86-assembly
cd ~/cases
uv run --project "$REPO" f77port analyze . myTest --receipt \
    --sun="-g -O -KPIC -DSYSV"
```

Everything still lands in `~/cases`, not the repo.

**Do not use `--directory`** for this. It changes the working directory into the
repo before running, so `.` no longer means your case directory:

```
$ uv run --directory "$REPO" f77port analyze . myTest ...
f77port: no files for set 't' in /home/.../SPARC-to-x86-assembly
```

Or set `UV_PROJECT` once instead of passing the flag every time:

```sh
export UV_PROJECT=/path/to/SPARC-to-x86-assembly
```

Set-based, one command:

```sh
f77port analyze ./cases myTest --compile
```

Inputs in `./cases` (any subset; **`myTest.sparc.s` required**):

| File | Role |
|---|---|
| `myTest.sparc.s` | **required** — SPARC reference (`f77 ... -c` then `dis`) |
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

1. **Never invent the Sun flags.** Use `f77port init --preset solaris9-32` (or
   `--sun="-g -O -KPIC -DSYSV"`), then let every command read `.f77port.json`.
   With no `-xarch`, Solaris 9 `f77` emits 32-bit SPARC — even on UltraSPARC v9.
2. **Trust the verdict, but know what it says.** `PASS` = the operation mix
   matches and the normalized assembly passed its verify gate, which is the
   precondition for bit-identity, not a runtime measurement of it. Only
   `exp/log/sin/pow` may differ by a few ulp, since those are library calls the
   tool does not rewrite. `FAIL` = do not splice.
3. **Never edit a `.sparc.s`.** It is the ground truth.
4. **Only write `*.new.x86.*`.** Never overwrite `.x86.s`, `.x86.f` or `.sparc.s`.
5. **Commit per concern** and keep the test suite green (see below).

## Other commands

```sh
f77port flags --sun="-g -O -KPIC -DSYSV"   # sun flags -> gfortran audit flags
f77port compare a.sparc.s b.x86.s --strict  # ratios, leaks, loop body
f77port compare a.sparc.s b.x86.s --receipt # one line, for relaying by hand
f77port normalize b.x86.s -o b.new.x86.s    # rewrite one listing
f77port pair foo.f foo.sparc.s --compile    # single file end to end
f77port graph ./src -o callgraph.yaml       # map routines and calls
f77port trace ./src cases/run17.dat         # rank the files to read
f77port improve ./src spline --sun="..."    # compare, normalize, probe
f77port numeric ./src/spline.sparc.f        # compare printed numbers
f77port build-lib ./src --sun="..." --name mylib  # assemble the archive
f77port doctor                              # is this machine ready?
f77port explain                             # what a report means
```

`--receipt` prints a single line under 100 characters so a result can be retyped
or read out from another machine:

```
myTest: PASS mix=clean dev=0.000 sp=2 x86=2 unf=1.00 loop=0.00
sample: FAIL mix=fma,x87 dev=0.500(fadd) only=fadd,fmul sp=2 x86=0 unf=1.00 loop=-
```

Columns are `verdict`, variance ops (`mix=`), worst class-share deviation and the
class causing it, classes present on one side only, op totals, unroll factor, and
the same deviation inside the hottest loop. See
[`docs/ASM_WORKFLOW.md`](docs/ASM_WORKFLOW.md#3-compare-sparcs-x86s).

## Finding the file to fix

`analyze` and `improve` prove the arithmetic of one routine. They cannot tell
you *which* routine to look at, and they cannot see into a library the program
links. Two commands do:

```sh
# map every routine and call across a tree and the libraries it links
f77port graph ./src -o callgraph.yaml --html graph.html --mermaid graph.mmd

# given an input file that produces a wrong result, rank the files to read
f77port trace ./src cases/run17.dat
```

`graph` reads the Makefile statically — it never runs a recipe — and follows
`include`, `$(MAKE) -C`, `-L` directories and library prerequisites, so a
routine inside `libmath/` is reachable and the report says which repo it came
from. The YAML document is written for an AI to read; the plotly page is for a
person; the Mermaid flowchart pastes into a document.

`trace` scores each routine by how much of the input's evidence it could
consume — a name that matches, a constant that appears in the source, distance
from the routine that reads input — and prints the reason for every rank. It
returns a ranked list, never a single answer.

```
 score  routine                  file                         why
  22.0  SPLINE                   spline.f:1                   input names SPLINE; input name TOL used here
  21.5  MAIN                     main.f:1                     input constant appears here; reads external input
  12.0  DGTSV_WRAP               dgtsv_wrap.f:1               input name N used here; called by MAIN
```

The ranking weights, the scan limit and the plotly URL are tunable from
`.f77port.json` under a `graph` section — `f77port init` writes the defaults,
and a partial section merges over them. A typo is rejected rather than silently
ignored, because a misspelled weight would leave the ranking wrong with no
diagnostic.

Full reference, including what the Makefile reader understands, what it
deliberately does not, and every tunable: [`docs/CALLGRAPH.md`](docs/CALLGRAPH.md).

### When the map looks wrong

A graph that is smaller than the tree suggests is usually a Makefile the reader
could not follow, not a bug in the scan. Two flags say which:

```sh
f77port graph ./src --diagnose   # what looks wrong, and which files to open
f77port graph ./src --digest     # a 16-character code for this exact graph
```

`--diagnose` prints a code and a ranked list of suspicions, each naming the
files to open:

```
F9W6-78S1-0EVF-84BB
[high] source-missing: 8 x the Makefile lists a source file that does not exist
    Makefile: source not found: b.f
    look at: Makefile
[high] include-missing: 1 x an INCLUDE resolved nowhere, so any CALL inside it is missing
    unresolved include 'trouble_sub.inc' (first seen in m.f)
[medium] unresolved-calls: 3 calls to names nothing defines
    MISSING1 <- L1, L2
```

The code fingerprints the **diagnosis**, not the graph, so two machines failing
the same way print the same code even when their routine counts differ. It is
Crockford base32 — no `I`, `L`, `O` or `U` — so it can be read off a screen and
typed back without ambiguity.

`--digest` fingerprints the graph itself, for comparing two machines:

```
H5WZ-Z6SQ-5TWZ-S96Y
routines=3000 defined=3000 external=0 calls=8994 resolved=8994 unresolved=0 files=3000 repos=1
```

Both are path-independent: the same tree at a different location prints the same
code. `--check CODE` compares a typed code against a tree and exits 0 or 1, so
it works in a script.

## Example workflow

A wrong result, from "the program prints the wrong number" to "the archive is
rebuilt with corrected assembly".

**1. Map the program.** Follow the Makefile into the libraries it links, so a
routine inside `libmath/` is reachable:

```sh
f77port graph ./src -o callgraph.yaml --html graph.html
```

Open `graph.html` and search for a routine to see its neighbourhood. Above 400
routines the page becomes a browser — one neighbourhood at a time, because
plotly draws every point on every frame and the whole graph at once is minutes
of layout. The panel collapses with the `c` key or the arrow button.

**2. Find the files that could consume the bad input.**

```sh
f77port trace ./src cases/run17.dat --files-only
```

`--files-only` prints bare paths, one per line, for piping into an editor:

```sh
f77port trace ./src cases/run17.dat --files-only | xargs $EDITOR
```

**3. Prove one routine.** `improve` is the whole chain — compare, normalize,
report, probe — with every filename derived:

```sh
f77port improve ./src spline --sun="-g -O -KPIC -DSYSV"
```

It writes `spline.new.x86.s` and prints a verdict. Omit the name to do every set
in the directory:

```sh
f77port improve ./src --sun="-g -O -KPIC -DSYSV"
```

**4. Check the numbers, not the instruction mix.** Two compilers can emit
different arithmetic sequences and still be bit-identical, so the instruction
comparison is advisory and the numeric probe is the answer:

```sh
f77port numeric ./src/spline.sparc.f
```

A reference is saved from the target machine once, then reused:

```sh
# on the Solaris box
f77port numeric spline.f --dump-driver > spline.ref
```

**5. Rebuild the archive.** `build-lib` prefers `NAME.new.x86.s` over
recompiling the Fortran, so the corrected assembly is what ships:

```sh
f77port build-lib ./src --sun="-g -O -KPIC -DSYSV" --name mylib
```

**6. Relay the result.** On a machine whose files cannot be copied off, the
receipt is one line under 100 characters:

```sh
f77port analyze . spline --receipt --sun="-g -O -KPIC -DSYSV"
```

```
spline: PASS mix=clean dev=0.000 sp=2 x86=2 unf=1.00 loop=0.00
```

## What normalization does

| Transformation | Reason |
|---|---|
| `vfmadd*` → `mul` + `add` | SPARC has no FMA; the reference rounded twice per `a*b+c` |
| MXCSR guard (frame- and leaf-relative slots) | force round-to-nearest, clear FTZ/DAZ, restore on return |
| verify gate | aborts on any surviving FMA / x87 / packed op |

## Why the audit flags matter

The mapped flag set removes all four compiler-introduced causes of divergence: FMA
contraction, 80-bit x87, vector reassociation, FTZ.

With them, `+ - * / SQRT` is *expected* to be bit-identical, and was measured to be
on 9/9 probe programs. That is the strongest result available and the reason the
flags are not optional. It is still not a guarantee for arbitrary code:

| case | expected agreement |
|---|---|
| `+ - * / SQRT` with the audit flags | bit-identical (measured 9/9) |
| `exp`, `log`, `sin`, `cos`, `pow`, `atan`, `erf`, `lgamma` | 1–3 ulp: different library kernel per platform, not rewritten |
| source that differs from the SPARC-era source | unbounded — fix the source |
| `REAL*16` / `long double` | 80-bit x87 vs binary128, not reconcilable |
| code that cannot be recompiled or changed | whatever it already is |

For the last four rows the goal is **closest achievable**, not bit-identical. See
[`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) for the ulp budget per type and
§7 of [`docs/MANUAL.md`](docs/MANUAL.md) for what to do at each row.

## Tests

```sh
uv run python -m unittest discover -s tests -t .
```

143 tests, under half a second. Runtime tests compile, assemble and **execute** the
normalized code; `tests/test_high_loop_drift.py` asserts the normalized build is
bit-identical to a two-rounding reference over 10,000 iterations.

The suite is stdlib `unittest` — no pytest, no plugins — so it runs anywhere the
tool does. Verified green on 3.8, 3.9, 3.10 and 3.11; `tests/test_packaging.py`
fails the build if the interpreter running it falls outside `requires-python`, or
if `.python-version` and `uv.lock` drift apart, or if a runtime dependency is ever
added.

## Validation against real SPARC

The test suite proves the normalized build matches a *modelled* two-rounding
reference. It does not prove the flag set matches real SPARC hardware. That was
checked separately, on a development machine, by cross-compiling to SPARC and
executing the result under QEMU, then comparing against x86 `gfortran 8.5` (the
RHEL 8 compiler, which is the deployment target).

Nine 10,000-iteration programs, run three ways, outputs compared bit for bit:

| case | shape | audit flags | 8.5 default |
|---|---|---|---|
| `itermap` | `x = x*a + b` | identical | **differs** |
| `drift` | `x = x*a + b`, plus a sum | identical | **differs** |
| `polyeval` | Horner degree-8 with feedback | identical | **differs** |
| `traprule` | 10,000-panel quadrature | identical | **differs** |
| `chaos` | logistic map, r=3.9 | identical | identical |
| `accum` | `Σ 0.1` in double | identical | identical |
| `spaccum` | `Σ 1e-7` in single | identical | identical |
| `verlet` | `x = x - d*dt` | identical | identical |
| `exprmix` | three multiply-add groupings | identical | identical |

**9/9 bit-identical with the audit set; 5/9 without it.** The four failures are
all one mechanism: gfortran 8.5 defaults to FMA contraction, emitting
`vfmadd132sd` for `a*b + c`, which rounds once instead of twice. SPARC has no
FMA, so those builds drift (~1.2e-13 on a 10,000-iteration loop).

The five that survive unguarded are the reason a tolerance-based test is not
enough: they produce plausible, wrong-in-principle numbers.

### Transcendentals are a separate contract

A 1600-argument sweep (8 families) compared as raw 64-bit hex patterns, glibc on
both architectures:

| test | args | differ | max ulp |
|---|---|---|---|
| `sin` wide range | 200 | 1 (0.5%) | 1 |
| `sin` large args (1234.5·n) | 200 | **0** | 0 |
| `cos` wide range | 200 | 0 | 0 |
| `log` near 1 (cancellation) | 200 | **0** | 0 |
| `log` across decades | 200 | 0 | 0 |
| `exp` wide range | 200 | 0 | 0 |
| `x**1.7` | 200 | 1 (0.5%) | 1 |
| `atan` wide range | 200 | 0 | 0 |
| **total** | **1600** | **2 (0.1%)** | **1** |

Only 1 ulp at 0.1% of arguments — and zero at large-argument `sin` and
`log` near 1, where divergence usually appears. This is **not** the 1–3 ulp
commonly assumed, and it is the reason `PASS` reports transcendental drift
separately rather than calling every case bit-identical.

Note this measures glibc-SPARC against glibc-x86 only. Sun's `libsunmath` is a
different implementation and was not available for comparison, so its difference
from glibc remains unmeasured. Treat transcendental calls as a tolerance, never
as bit-identity.

## Docs

| File | Purpose |
|---|---|
| [`docs/MANUAL.md`](docs/MANUAL.md) | workflow, exit codes, source porting, flags, numerics, Fortran/C boundary |
| [`docs/ASM_WORKFLOW.md`](docs/ASM_WORKFLOW.md) | command reference, report interpretation, build splicing |
| [`docs/CALLGRAPH.md`](docs/CALLGRAPH.md) | the Makefile reader, what it follows and what it refuses, every tunable |
| [`docs/FLOATING_POINT.md`](docs/FLOATING_POINT.md) | numerics contract, measured drift |