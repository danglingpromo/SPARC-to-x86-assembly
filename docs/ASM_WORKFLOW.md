# ASM_WORKFLOW — command reference

Everything `f77port` can do, stated as rules an agent can follow mechanically.
For *why* the transformations exist see `FLOATING_POINT.md`.

---

## 0. Prerequisites — do this once per project

```sh
f77port init --preset solaris9       # writes .f77port.json
f77port doctor                       # confirm gfortran + audit flags work
```

`.f77port.json` (edit freely; add to `.gitignore`):

```json
{
  "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
  "sparc_mode": "v8plus",
  "compiler": "gfortran",
  "extra_compiler_flags": []
}
```

`sparc_mode` decides word size: `v8`/`v8plus` → 32-bit, `v9` → 64-bit. When the
flag list contains `-xarch=`, `f77port init` derives the mode from it — that is the
flag that makes Solaris 9 `f77` emit 64-bit UltraSPARC code, so leaving it out of
the config would misrepresent the reference.

**Sun-flag resolution order — first hit wins:**

1. `--sun="..."` on the command line
2. `$F77PORT_SUN_FLAGS`
3. `.f77port.json` in the cwd or any parent
4. interactive prompt (saved on answer)

Use `--no-prompt` in scripts; it fails with exit 5 instead of prompting.

**Do not guess flags.** `-KPIC` changes nothing numerically (add `-fPIC` if the
object goes into a shared library). `-DSYSV` selects source branches — treat a
`#ifdef SYSV` mismatch as a real bug, not a rounding issue.

---

## 1. `analyze DIR NAME` — the main command

```sh
f77port analyze ./cases myTest            # compare + write myTest.new.x86.s
f77port analyze ./cases myTest --compile  # ...plus myTest.new.x86.o
f77port analyze ./cases myTest --dry-run  # report only, write nothing
f77port analyze ./cases myTest --json     # machine-readable summary
```

Steps, in order:

1. discover every `NAME.{sparc,x86}.{f,F,s}` that exists;
2. **require `NAME.sparc.s`** — otherwise exit 2 with the `f77 -S` recipe;
3. compile `NAME.x86.f`/`.F` with the audit flags **iff** `NAME.x86.s` is absent;
4. compare (ratios, unroll factor, leaks, loop body) → PASS / FAIL;
5. normalize (FMA split + MXCSR guard) and re-verify;
6. write `NAME.new.x86.s` (+ `.o` with `--compile`).

**Writes only `.new.x86.*`.** Inputs are never modified.

---

## 2. Reading the output

`PASS` means: same FP operations in the same proportion, no FMA/x87/packed, and
the normalized output passed its verify gate. Only transcendental calls may differ.

It does **not** mean the two builds were run and produced the same numbers. The
tool compares assembly text and never executes it. What makes bit-identity likely
is the combination of the audit flag set (which removes every mechanism that can
change rounding) and `normalize` (which splits FMA and forces the MXCSR). See
"Validation against real SPARC" in the README for the evidence behind that.

| Report line | Meaning | Agent action |
|---|---|---|
| `ratio check: OK` + `leak check: OK` | same computation | accept; tolerance only for libm |
| `classes only on SPARC side` | x86 computes **less** math | inspect source for `#ifdef`, removed loop |
| `classes only on x86 side` | x86 computes **more** math | vectorised reduction or inlined helper |
| `class <x> share differs` | different expression | diff source vs SPARC-era source |
| `fma xN present` | contraction leaked | rebuild with `-ffp-contract=off` |
| `x87 xN present` | 80-bit intermediates | `-mfpmath=sse`; audit `long double`/`REAL*16` |
| `packed xN present` | vectorisation | `-fno-tree-vectorize`; check `-xvector` unused |
| `inferred unroll factor` | how much SPARC unrolled | explains absolute-count differences |

The **dominant loop body** section repeats the ratio check inside the hottest loop,
so full unrolling cannot hide a mismatch in absolute counts.

Loop bodies are sliced from the backward branch back to its target label, and —
on SPARC only — **include the branch delay slot**. SPARC executes the instruction
after a branch whether or not it is taken, and compilers put real work there:

```sparc
.L2:
        fmuld   %f8, %f12, %f8
        addcc   %g1, -1, %g1
        bne,pt  %icc, .L2
         faddd  %f8, %f10, %f8     <- delay slot, executes every iteration
```

x86 has no delay slot, so a body ends at the branch. If the two sides disagree
only in the loop-body section while the whole-file check passes, check whether one
side's compiler moved work into or out of that position before concluding the
source differs.

One caveat on reading `class <x> share differs`: a low deviation at loop level is
evidence the **operation mix** matches, not that results match. The comparator
counts operations; it never runs the code. Two builds can agree on every count and
still return different numbers if the operations are ordered differently.

---

## 3. `compare SPARC.S X86.S`

```sh
f77port compare myTest.sparc.s myTest.x86.s --strict --json
```

`--strict` exits 2 on any ratio or leak failure (use in CI). `--json` appends a
machine-readable summary. No compilers required — pure text analysis.

### `--receipt` — one line, for relaying by hand

```sh
f77port compare myTest.sparc.s myTest.x86.s --receipt
```

prints a single line under 100 characters, designed to be retyped or read out
when you are not at the machine that ran it:

```
myTest: PASS mix=clean dev=0.000 sp=2 x86=2 unf=1.00 loop=0.00
sample: FAIL mix=fma,x87 dev=0.500(fadd) only=fadd,fmul sp=2 x86=0 unf=1.00 loop=-
empty.s: EMPTY mix=clean dev=0.000 sp=0 x86=0 unf=1.00 loop=-
```

| Field | Meaning |
|---|---|
| `PASS` / `FAIL` / `EMPTY` | `EMPTY` = no FP operations parsed at all, so nothing was proven |
| `mix=` | variance ops present on the x86 side. `clean` is what you want; otherwise `fma`, `x87`, `packed`, `transc_inline` |
| `dev=` | worst whole-file class-share deviation, with the offending class in parentheses when it is above 0.001 |
| `only=` | FP classes present on one side only — the signal that the two builds do different work |
| `sp=` / `x86=` | total FP operations counted on each side |
| `unf=` | inferred unroll factor (SPARC ÷ x86) |
| `loop=` | same deviation computed inside the dominant loop body, or `-` if no loop was found |

`--receipt` also works on `analyze`, where the line gains `out=NAME.new.x86.s`
when an output was written. Send that one line and nothing else is needed to
start diagnosing.

---

## 4. `normalize X86.S`

```sh
f77port normalize myTest.x86.s -o myTest.new.x86.s
f77port normalize myTest.x86.s --shims      # route exp/log/sin -> __f77port_*
```

| Flag | Effect |
|---|---|
| `--no-fma` | skip FMA splitting |
| `--no-guard` | skip the MXCSR guard |
| `--no-verify` | skip the gate (**avoid**: removes the safety net) |
| `--shims` | rewrite transcendental PLT calls to `__f77port_*` |

The **verify gate refuses to write output** if any FMA, x87 or packed operation
survives. That is the intended behaviour: the tool never guesses.

### MXCSR guard placement

| Function shape | Slot addressing |
|---|---|
| has a frame pointer (`pushq %rbp`) | `-N(%rbp)`, below the compiler's deepest local |
| leaf, no frame pointer | `%rsp`-relative, undone before each `ret` |
| makes calls but no frame pointer | **skipped** + warning — add `-fno-omit-frame-pointer` |

Restore is emitted **before** `leave`/`popq %rbp`: once `leave` runs, `%rbp` no
longer points at our frame.

---

## 5. `pair SOURCE SPARC.S` — single file

```sh
f77port pair foo.f foo.sparc.s --compile
```

Compiles `foo.f` with the mapped flags, compares against `foo.sparc.s`, normalizes,
optionally assembles. Use `analyze` when your files already follow the set naming.

---

## 6. Splicing into the real build

The normalized object exports the same symbol as the compiler output (verified with
`nm`, e.g. `T saxpy_`):

```make
# replace the object in the archive
libfoo.a: $(OBJS) myTest.new.x86.o
	ar r libfoo.a $(OBJS) myTest.new.x86.o

# or build the source file from the normalized assembly
myTest.o: myTest.new.x86.s
	gcc -c -g -fPIC myTest.new.x86.s -o myTest.o
```

Keep the un-normalized `.x86.s` for comparison; it is not part of the build.

---

## 7. Hunt loop when full-program tests show drift

1. Run the full test; note which outputs drift.
2. Bisect the sources: build half with audit flags, half normally; see which half
   moves the deltas.
3. For a suspect file, obtain its `foo.sparc.s` and run `analyze`.
4. Follow the verdict table in §2.
5. Re-run the tests. `PASS` files should stop contributing drift.

---

## 8. Limits (by design)

* Static text analysis only — no SPARC execution, no emulator, no network.
* One instruction set per invocation (SPARC reference, x86-64 target).
* Unsupported FMA forms (`vfnmadd*`, FMA4) and memory-destination FMAs raise
  `UnsupportedError` (exit 3) — never guessed.
* Transcendentals are not made bit-identical. `--shims` calls
  `shims/sun_libm_shim.c`, which currently forwards to glibc; edit that file to
  substitute a different kernel.