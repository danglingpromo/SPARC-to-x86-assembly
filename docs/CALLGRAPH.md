# Call graph and input tracing

Two commands that answer a question the rest of the tool cannot: **when the
program produces a wrong number, which source files could possibly be
responsible?**

`analyze` and `improve` prove the arithmetic of one routine. They cannot tell
you which routine to look at, and they cannot see into a library the program
links. This pair does both.

```sh
f77port graph ./src -o callgraph.yaml --html graph.html --mermaid graph.mmd
f77port trace ./src cases/run17.dat
```

---

## 1. Why this exists

A ported program gives a wrong answer on one input file. The cause is somewhere
in a chain of calls, and the chain may leave the program and enter a linked
library. Reading every file is not an option on a machine that is not fast, and
guessing costs a rebuild and a test run each time.

So the tool does two things:

1. **`graph`** reads the source tree, follows the Makefile to the libraries it
   links, and records every routine and every call between them. The result is
   a YAML document, a plotly page, and a Mermaid flowchart.
2. **`trace`** takes one input file and ranks the routines whose source could
   plausibly consume it, with a reason for each rank.

The output is a ranked list, never a single answer. A single answer would be a
guess dressed up as a conclusion, and a wrong guess is worse than no guess.

---

## 2. `f77port graph`

```sh
f77port graph DIR [DIR...] [-o callgraph.yaml] [--html FILE] [--mermaid FILE]
```

### What it reads

Each `DIR` is scanned. If it holds a `GNUmakefile`, `makefile` or `Makefile`,
that file decides which sources belong to the build — a file the Makefile does
not mention is not part of the program and is excluded. Without a Makefile,
every source file under the tree is scanned.

The Makefile reader is static. It never runs a recipe, because running a recipe
on the target machine is exactly what this tool must not do. It understands:

| Construct | Example |
|---|---|
| assignments | `FC = gfortran`, `:=`, `?=`, `+=` |
| references | `$(VAR)`, `${VAR}`, `$(VAR:.f=.o)`, `$(VAR:%.f=%.o)` |
| functions | `wildcard`, `patsubst`, `subst`, `addprefix`, `addsuffix`, `notdir`, `dir`, `basename`, `suffix`, `filter`, `filter-out`, `strip`, `sort`, `firstword`, `lastword`, `word`, `words`, `foreach`, `if`, `call`, `value`, `origin` |
| includes | `include`, `-include`, `sinclude`, with globs, recursively |
| rules | `prog: a.o b.o libmath.a -lfoo` |
| recipes | `-lfoo`, `-Ldir`, `libbar.a` in the link line |
| sub-makes | `$(MAKE) -C libmath`, `--directory=`, `-f`, to any depth |
| include dirs | `-Iinclude`, in a recipe or a variable |

`$(shell ...)` and `!=` are **never executed**. They are recorded as
unresolved, and the report says the source list is incomplete. A Makefile that
computes its sources with `$(shell find ...)` is common, and running it would
mean executing arbitrary commands from a file the tool was merely pointed at.

### Following libraries

This is the part that matters. A call to `DGTSV` is not in the tree; it is in
LAPACK. The edge is kept and marked unresolved, because "your answer depends on
LAPACK" is exactly the fact a reader needs.

When the Makefile names a library directory that contains sources, those are
scanned too:

```make
LIBS = -Llibmath -lmath -llapack -lm
prog: $(OBJ) libmath/libmath.a
	$(FC) -o prog $(OBJ) $(LIBS)
```

`libmath/` is scanned as a second repo, so a routine inside it is reachable and
the report says which repo it came from. A library built by a sub-make
(`$(MAKE) -C libmath`) or as a prerequisite (`prog: libmath/libmath.a`) has its
own Makefile read for the same reason.

### Nested Makefiles

A project laid out as `main/`, `liba/`, `libb/` with a top-level Makefile that
only recurses is the common case, and it is handled:

```make
# Makefile
all:
	$(MAKE) -C main
```

```make
# main/Makefile
prog: $(SRC)
	$(FC) -o prog $(SRC) -L../liba -la -L../libb -lb
```

Each sub-make is scanned as **its own repo**, not merged into the parent. That
is deliberate: a sub-make's relative paths mean something different from the
parent's, so `-L../liba` in `main/Makefile` resolves against `main/`, not
against the top of the tree. Merging them was the bug that produced "20000
routines, 12000 unresolved calls" on a real tree — the graph held the top-level
routine and nothing else.

Recursion is followed to any depth, a cycle terminates, and a sub-make reached
through an `include` is followed too.

A tree the Makefile does not mention can be added by hand:

```sh
f77port graph ./src --also /opt/lapack-src -o callgraph.yaml
```

### Shared includes

A Fortran 77 project keeps its global declarations in `.inc` files and its
shared prototypes in `.h` files, and both are included from many places. The
scanner reads through them, because a `CALL` written inside an include is a
call the program makes:

```fortran
C     calls.inc
      CALL A_INIT(NMAX)
      CALL B_INIT(NMAX)
```

```fortran
      PROGRAM M
      INCLUDE 'globals.inc'
      INCLUDE 'calls.inc'
      END
```

Without this, `M` looked like a leaf and every call into the libraries was
unresolved — the exact symptom this feature exists to fix.

Resolution order is what the compilers do:

1. the directory of the file doing the including;
2. every `-I` directory the Makefile names, in order;
3. the project root.

`-I` is read from the Makefile, including from a variable (`CFLAGS = -Iinclude`)
and from a sub-make. A relative `-I` resolves against the Makefile that wrote
it, for the same reason `-L` does.

An include file is **never scanned as its own translation unit**. A `.inc` or
`.h` is not compiled alone, and scanning it standalone would invent a routine
for every declaration block and credit it with calls it does not make. Its
contents are read through the file that includes it, which is where the calls
belong.

For C, quoted `#include "local.h"` is followed so an `inline` function in a
shared header is visible. Angle-bracket includes are not: reading
`/usr/include` would add thousands of routines that are not part of the
program. A function-like macro that expands to a call is recorded as both the
macro and its target, so `CHECK(x)` shows the dependency rather than stopping
at a name that resolves to nothing.

A missing include is reported once, not once per including file.

### Name resolution

Fortran is case-insensitive, so `CALL SPLINE` and `subroutine spline` are the
same routine. C is case-sensitive, but a Fortran caller reaching a C function
goes through the compiler's mangling: `g77` and `gfortran` append an underscore,
so `CALL SPLINE` lands on `spline_`. Both spellings are tried, in this order:

1. the name as written;
2. lowercased;
3. with a trailing underscore;
4. without a trailing underscore.

If two files define the same name, **every** definition is recorded rather than
one being picked. An ambiguous name stays visible instead of silently resolving
to the wrong file.

### Outputs

**YAML** (`-o`, default `callgraph.yaml`) — the document an AI reads:

```yaml
meta:
  tool: f77port
  kind: callgraph
  roots:
    - "/src"
  stats:
    routines: 4
    defined: 4
    external: 0
    edges: 4
    resolved_edges: 3
    files: 4
    repos: 2
repos:
  - name: proj
    root: "/src"
    kind: makefile
    makefile: "/src/Makefile"
    sources: 2
    lib_names:
      - math
      - lapack
  - name: libmath
    root: "/src/libmath"
    kind: libdir
routines:
  - name: SPLINE
    language: fortran
    file: "/src/spline.f"
    line: 1
    repo: proj
    defined: true
    calls:
      - TRIDIAG
    called_by:
      - MAIN
    signature: "SUBROUTINE SPLINE(X, N, TOL)"
edges:
  - from: MAIN
    to: SPLINE
    resolved: true
    targets:
      - SPLINE
unresolved:
  - DGTSV_WRAP -> DGTSV
notes: []
```

The order is deliberate: what was scanned, then what was found, then the gaps.
A reader wants to know the scope before the result, and wants the gaps last so
they are not mistaken for the result.

**plotly HTML** (`--html`) — a self-contained page. plotly.js comes from a CDN
by default; `--plotly-js FILE` inlines a local copy for a machine with no
network. The layout is computed in Python, not by plotly: a force-directed
layout would put a routine somewhere different on every run, which makes two
reports impossible to compare. Depth from the roots decides the row, and the
order within a row is chosen to reduce crossings, so the same graph always
draws the same picture.

Colour carries language, size carries fan-in, and a dashed edge means the
callee was never found.

#### Large graphs: the focus browser

plotly draws every point on every frame, so a graph of tens of thousands of
routines is minutes of layout and a page that cannot be panned. Above
**400 nodes** the page becomes a browser instead of a single picture:

- a search box and a list of routines, busiest first;
- clicking a routine draws **only its neighbourhood** — two hops out, capped at
  40 neighbours per hop;
- the page ships the node list and adjacency, not 20k pre-built figures, so it
  stays a few hundred KB.

The cap matters: a hub called by 500 routines would otherwise redraw the same
problem one level down. Two hops is enough to see a routine, its callers and
its callees without pulling in the whole tree.

Below the threshold the whole graph is drawn at once, which is what you want
for a single library.

**Mermaid** (`--mermaid`) — a flowchart for pasting into a document or a chat.
Mermaid is the format an AI reads most reliably.

---

## 3. `f77port trace`

```sh
f77port trace DIR INPUT [-n 10] [-o trace.yaml] [--json]
f77port trace --graph callgraph.yaml INPUT
```

The input file is used as evidence. It is scanned for the tokens it contains —
names and distinctive numbers — and each routine is scored by how much of that
evidence it could plausibly consume.

### The ranking

| Evidence | Weight | Why |
|---|---|---|
| a name in the input matches a routine | strongest | the input is naming the thing it configures |
| a number in the input appears in the source | strong | a tolerance of `1.0e-8` in both is not a coincidence |
| a name in the input appears in the source | strong | catches a variable the input sets, e.g. `TENSION` |
| caller or callee of a strong match | moderate | the wrong number may be produced before or after the call |
| distance from the routine that reads input | moderate | the value enters there and travels along the calls |
| the routine reads external input | weak | it is where the input enters the program |
| the source is available | weak | a routine with no source cannot be fixed |

The absolute weights do not matter; the ordering does, and it is asserted in
the tests.

Numbers are compared as **parsed values**, not as text: the input says `1.0e-8`
and the source says `1.0E-8`, and those are the same constant. A bare integer
below 100 is dropped — it is a loop bound or an array index, not a tolerance,
and keeping it would match every loop in the program.

The "distance from the input reader" term is what makes a bare-numbers input
useful. With no names to match, every routine would score the same and the
ranking would be alphabetical noise; the data path is the only evidence there
is.

### Output

```
input cases/run17.dat
  names   : 3
  numbers : 2

 score  routine                  file                         why
----------------------------------------------------------------------------
  22.0  SPLINE                   spline.f:1                   input names SPLINE; input name TOL used here; source is available
  21.5  MAIN                     main.f:1                     input constant appears here; input name TOL used here; reads external input
  12.0  DGTSV_WRAP               dgtsv_wrap.f:1               input name N used here; source is available; called by MAIN
  11.2  TRIDIAG                  tridiag.f:1                  input name TOL used here; source is available; called by SPLINE

files to look at, best first:
  /src/spline.f
  /src/main.f
  /src/libmath/dgtsv_wrap.f
  /src/libmath/tridiag.f
```

`--json` and `-o FILE` give the same ranking in a machine-readable form, for
feeding to an AI or diffing two runs.

`--files-only` prints just the paths, one per line, so the result can be piped
straight into an editor:

```sh
f77port trace ./src cases/run17.dat --files-only | xargs vim
```

### Reusing a graph

`--graph callgraph.yaml` reads a document written earlier instead of rescanning
the tree. The answer is identical — the document records every routine, its
file, its line, and its calls — and it is much faster on a large tree.

---

## 4. A worked example

The situation: `prog` gives a wrong number on `cases/run17.dat`, and the
spline code is suspected but not proven.

```sh
# 1. map the program and everything it links
f77port graph ./src -o callgraph.yaml --html graph.html

# 2. look at the picture
xdg-open graph.html

# 3. ask which files the input reaches
f77port trace --graph callgraph.yaml cases/run17.dat
```

If the top candidate is in `libmath/`, the bug is in the library, not the
program — which is the case that is invisible without following the Makefile.

If the ranking is unhelpful, the input probably reaches a library the Makefile
does not name. Add it and try again:

```sh
f77port trace ./src cases/run17.dat --also /opt/lapack-src
```

---

## 5. Limits

These are stated rather than hidden, because a confident wrong answer is worse
than a stated gap.

- **No preprocessing.** `#ifdef` is not evaluated, so a call inside a
  conditional block is recorded whether or not the condition holds. A
  function-like macro that expands to a call is recorded as both the macro and
  its target, but a macro that expands to a *declaration* is not interpreted.
- **No symbol table.** `x = a(i)` where `a` is an array is indistinguishable
  from a function call without one. The scanner only records a call when the
  name is declared `EXTERNAL` or appears as `CALL`, which keeps the graph
  honest at the cost of missing some expression-form calls.
- **No `$(shell ...)`.** A Makefile that computes its source list with a shell
  command is recorded as unresolved, not executed.
- **No archive inspection.** A `.a` file is followed to the Makefile that
  builds it, not read. A library with no source in the tree is a name and
  nothing more.
- **No `make -n`.** The Makefile is read, never run, so a source list computed
  by a shell command is reported as unresolved rather than resolved.
- **Heuristic ranking.** The trace ranks; it does not prove. The reason for
  each rank is printed so the reader can judge it.

---

## 6. Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 2 | bad directory, missing input, empty graph, or nothing matched |

`trace` exits 2 when nothing matched, so a script can tell "no candidates" from
"candidates found".

---

## 7. Tuning from the config file

The ranking weights, the scan limit and the plotly URL are policy, not domain
facts, so they live in `.f77port.json` under a `graph` section. `f77port init`
writes the defaults; a partial section merges over them, so a user who only
wants a different CDN does not restate every weight.

```json
{
  "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
  "graph": {
    "max_files": 20000,
    "plotly_cdn": "https://cdn.plot.ly/plotly-2.27.0.min.js",
    "weights": {
      "name": 10.0,
      "number": 6.0,
      "caller": 3.0,
      "callee": 2.0,
      "reads_input": 1.5,
      "defined_here": 1.0,
      "on_path": 4.0,
      "path_decay": 0.75
    }
  }
}
```

| Key | Meaning |
|---|---|
| `max_files` | stop scanning after this many source files |
| `plotly_cdn` | where the HTML page loads plotly.js from; `--plotly-js` wins |
| `weights.name` | a name in the input matching a routine |
| `weights.number` | a constant in the input appearing in the source |
| `weights.caller` / `callee` | association with a strong match |
| `weights.reads_input` | the routine reads external input |
| `weights.defined_here` | tie-breaker: the source can actually be edited |
| `weights.on_path` | bonus for being on the data path out of a reader |
| `weights.path_decay` | how fast that bonus decays per call (≤ 1.0) |

A typo is rejected rather than ignored: `graph.weights.nmae` is a configuration
error, because a silently ignored weight would leave the ranking wrong with no
diagnostic. `path_decay` above 1.0 is also rejected — distance would then
*increase* the score.

A codebase where every routine reads input needs `reads_input` turned down, or
that evidence drowns the real signal:

```json
{ "graph": { "weights": { "reads_input": 0.0 } } }
```

`graph` and `trace` work without a config file at all — they do not need the
Sun flags, so they run in a directory that has never been through
`f77port init`. A config that exists but cannot be parsed is reported and
ignored rather than stopping a read-only scan.

---

## 8. Running on another machine

The tool has no third-party dependencies, so it runs anywhere Python 3.8-3.11
does. Two ways to use it on a machine where you do not want to install it:

```sh
# straight from a checkout, no install
PYTHONPATH=/path/to/SPARC-to-x86-assembly python3 -m f77port graph ./src

# or install it into a venv
python3 -m venv .venv && .venv/bin/pip install -e /path/to/SPARC-to-x86-assembly
```

The plotly page needs a browser and, by default, network access for the CDN.
On an air-gapped machine, download `plotly-2.27.0.min.js` once and inline it:

```sh
f77port graph ./src --html g.html --plotly-js /path/to/plotly-2.27.0.min.js
```

The YAML and Mermaid outputs need nothing at all.
