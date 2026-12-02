# ASM_WORKFLOW — how to use `f77port` on one file at a time

This is the operating manual. Read `FLOATING_POINT.md` for *why* the tool does these
things.

---

## 1. What you hand the tool

For each suspect Fortran file `foo.f` you need **two** files side by side:

| File | Origin | Purpose |
|---|---|---|
| `foo.sparc.s` | `f77 -g -O -KPIC -DSYSV -S foo.f` **on the Solaris box** | the reference: the exact rounding sequence your golden numbers came from |
| `foo.f` | the source | the tool compiles this on x86 to compare |

You never need a SPARC machine at run time — the tool only *reads* `foo.sparc.s`.

---

## 1a. First-time setup: `f77port init`

The tool must never guess how the SPARC reference was built, so record it once:

```sh
f77port init --preset sc42            # -g -O -KPIC -DSYSV, SPARC v9
# or answer interactively:
f77port init                          # prompts for flags + SPARC mode, saves config
# or be explicit:
f77port init --sun="-g -O -DSYSV" --sparc-mode v9
```

This writes `.f77port.json` in the project root (add it to `.gitignore`). Every
later command reads it, so you never retype the flags. The config looks like:

```json
{
  "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
  "sparc_mode": "v9",
  "sparc_bits": 64,
  "compiler": "gfortran",
  "extra_compiler_flags": []
}
```

`sparc_mode` is authoritative for word size (`v8`/`v8plus` are 32-bit, `v9` is
64-bit), so you do not set `sparc_bits` by hand.

### Flag resolution order (first hit wins)

1. explicit `--sun="..."` on the command line
2. `$F77PORT_SUN_FLAGS` environment variable
3. `.f77port.json` in the current directory or any parent
4. interactive prompt (the answer is saved to `.f77port.json`)

Use `--no-prompt` in scripts/CI to fail instead of prompting.

### Useful commands

```sh
f77port presets        # list known Sun WorkShop build configurations
f77port explain        # what each FP op class means and how to read a report
f77port doctor         # verify gfortran/gcc and the audit flags work here
f77port flags --audit-summary   # show the mapped flags and why each is present
```

---

## 1b. Set-based workflow: `f77port analyze DIR NAME`

If your files are laid out as a matched set, one command does the whole job:

```
DIR/
  NAME.sparc.f   NAME.sparc.F   NAME.sparc.s     <- Solaris side (.s required)
  NAME.x86.f     NAME.x86.F     NAME.x86.s       <- x86 side (.s made if absent)
```

```sh
f77port analyze ./cases myTest                 # compare + write NAME.new.x86.s
f77port analyze ./cases myTest --compile       # ...and assemble NAME.new.x86.o
f77port analyze ./cases myTest --dry-run       # report only
f77port analyze ./cases myTest --json          # machine-readable summary
```

What it does, in order:

1. **discovers** every `NAME.{sparc,x86}.{f,F,s}` present (any subset);
2. **requires `NAME.sparc.s`** — the SPARC reference cannot be produced on the
   target machine, so if it is missing you get the exact command to run on the
   Solaris box: `f77 -g -O -S NAME.f -o NAME.sparc.s`;
3. **compiles `NAME.x86.f`/`.F`** with the mapped audit flags if `NAME.x86.s`
   is absent (uses `NAME.x86.s` as-is otherwise, so a build you already trust is
   never overwritten);
4. **compares** the two listings — op-class ratios, unroll factor, variance leaks,
   dominant loop body — and gives a **PASS/FAIL verdict**;
5. **normalizes** the x86 listing (FMA split, MXCSR guard) and re-verifies;
6. **writes** `NAME.new.x86.s` (+ `.o` with `--compile`, + `.f` only if an agent
   edits source). **Nothing existing is ever modified.**

The `.new.x86.s` file carries a header naming the set, the SPARC reference and the
listing it was derived from:

```
# f77port normalized assembly -- do not hand-edit blindly
#   source set : myTest
#   reference  : myTest.sparc.s
#   derived from: myTest.x86.s
```

Interpretation follows `docs/FLOATING_POINT.md`: `PASS` means arithmetic matches
the reference bit for bit and only transcendental calls may differ by a few ulp.
`FAIL` lists exactly what is wrong and tells you not to splice the object yet.

---

## 2. The one command you will mostly use

```sh
cd /path/to/project
python3 -m f77port pair foo.f foo.sparc.s --compile
```

`pair` does, in order:

1. translates the build flags (`-g -O -KPIC -DSYSV` → audit `gfortran` set),
2. runs `gfortran -S foo.f -o foo.x86.s`,
3. prints the **comparison report** (histograms + leak check + ratio check),
4. rewrites `foo.x86.s` → `foo.f77port.s` (FMA split, MXCSR guard, optional shims),
5. runs the **verify gate** and refuses to write if anything is wrong,
6. `--compile` assembles the result with `gcc -c` into `foo.o`.

`foo.o` is the drop-in replacement for the object the normal build produced for
`foo.f`. Splice it into the existing Makefile (see §5).

### If `gfortran` is not on the target

You can do the two halves separately wherever the compilers live:

```sh
# where gfortran exists:
gfortran $(python3 -m f77port flags --sun="-g -O -KPIC -DSYSV" | tail -1) \
         -S foo.f -o foo.x86.s

# anywhere (pure Python, no SPARC needed):
python3 -m f77port compare foo.sparc.s foo.x86.s
python3 -m f77port normalize foo.x86.s -o foo.f77port.s
gcc -c foo.f77port.s -o foo.o
```

---

## 3. Reading the report

```
-- ratio check (unroll-invariant) --
  OK: worst class-share deviation 0.000

-- variance-leak check (x86 must be clean) --
  OK: no FMA / x87 / packed / inline-transcendental ops
```

| Report says | Meaning | Next action |
|---|---|---|
| `ratio check: OK` + `leak check: OK` | both compilers perform the **same FP operations** | remaining deltas are rounding/libm only — set a per-test tolerance |
| `FAIL: classes only on SPARC side` | the x86 build does **less** math (e.g. an `#ifdef SYSV` branch resolved differently, or a loop was optimised away) | inspect the source for `#ifdef` / Sun extensions |
| `FAIL: classes only on x86 side` | the x86 build does **more** math (vectorised reduction, inlined helper) | this is where to look for the delta |
| `FAIL: class <x> share differs` | a different expression is being computed | diff the source against the SPARC-era source |
| `FAIL: fma xN present` | FMA contraction leaked in | rebuild with `-ffp-contract=off` (the audit set already does) |
| `FAIL: x87 xN present` | 80-bit intermediates in use | rebuild with `-mfpmath=sse`; check no `long double`/`REAL*16` |
| `FAIL: packed xN present` | vectorisation | `-fno-tree-vectorize`, and check `-xvector` was not used on SPARC |

The **inferred unroll factor** tells you by how much the SPARC build unrolled the
dominant loop; that is why absolute counts are not compared directly.

---

## 4. What `normalize` changes and why

| Rewrite | Reason |
|---|---|
| `vfmadd*{ss,sd}` → `mul`+`add` | SPARC has no FMA hardware, so the reference rounded twice per `a*b+c` |
| MXCSR guard in the prologue | forces round-to-nearest, clears FTZ/DAZ so denormals behave as on SPARC |
| `call exp@PLT` → `call __f77port_exp` (with `--shims`) | lets you substitute a Sun-matching kernel later; default passes through to glibc |

The guard reserves 16 bytes below the frame so argument access, locals and stack
alignment are unchanged, and restores the caller's MXCSR before every `ret`.

If the file uses **no frame pointer** (`-fomit-frame-pointer`), the guard is skipped
and the tool says so — compile with `-fno-omit-frame-pointer` to enable it.

---

## 5. Splicing the object into the real build

The normalized object defines exactly the same symbol as the compiler output
(verified with `nm` in the tests, e.g. `T saxpy_`). Two options:

```make
# Option A - replace the object in the archive
libfoo.a: $(OBJS) foo.o
	ar r libfoo.a $(OBJS) foo.o

# Option B - build the single file from the normalized assembly
foo.o: foo.f77port.s
	gcc -c -g -fPIC foo.f77port.s -o foo.o
```

Keep the un-normalized `foo.x86.s` for comparison; it is not part of the build.

---

## 6. Suggested hunt loop

1. Run the full test, note which outputs drift.
2. Bisect the source: compile half the files with normal flags, half with the audit
   set; see which half moves the deltas.
3. When you have a suspect `foo.f`, get its `foo.sparc.s` and run `pair`.
4. Trust the report: ratios OK ⇒ stop editing code, widen tolerance to the measured
   drift (typically ≤1e-13 for `+ - * /`, ≤ few ulp for transcendentals). Ratios
   not OK ⇒ the file computes something different and must be fixed.

---

## 7. Limits (by design)

* Only one instruction set per invocation (SPARC reference vs x86-64 target).
* Unsupported FMA forms (`vfnmadd*`, FMA4) and memory-destination FMAs raise
  `UnsupportedError` — the tool never guesses.
* No SPARC execution, no emulator, no network: everything is static text analysis.
* Transcendentals are *not* made bit-identical; the shim layer exists to let you do
  that later if a specific call site proves it matters.