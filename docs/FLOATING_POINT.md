# FLOATING_POINT — the numerics contract for this port

Everything the tool does exists to satisfy this one-page contract.

The goal is **the closest match to the original decimal results that the
arithmetic allows**. Bit-identity is the best case, not the definition of success:
where it is unreachable (§1.1), the contract is a bounded ulp difference and the
tool says so rather than calling it a failure.

---

## 1. What must match, and how closely

| Operation | Requirement between SPARC reference and x86 build |
|---|---|
| `+ - * /` on `REAL`/`DOUBLE PRECISION` | **bit-identical** with the audit flags |
| `SQRT` | **bit-identical** (IEEE correctly-rounded on both) |
| integer ↔ float conversion, `INT()`, `NINT()` | bit-identical |
| `EXP`, `LOG`, `SIN`, `COS`, `TAN`, `ASIN`, `ACOS`, `ATAN2`, `**` (non-integer) | within a documented few-ulp tolerance (target: ≤1e-13 relative, well inside 1e-6 absolute for the program's outputs) |
| comparisons, `ABS`, `MIN`, `MAX`, sign ops | bit-identical |

If the first four rows are bit-identical and only the transcendental row drifts,
the program's results agree to better than 1e-6 by a wide margin.

### 1.1 Where bit-identity is not reachable

Say these plainly rather than treating them as defects:

| Case | Why it cannot match | Best achievable |
|---|---|---|
| transcendental calls | each platform links a different `libm` kernel; the tool does not rewrite library code | 1–3 ulp, measured 1 ulp at 0.1% of arguments |
| `REAL*16` / `long double` | SPARC is binary128; x86-64 is 80-bit x87 | not reconcilable — change the type or accept the loss |
| source that differs from the SPARC-era source | different expression, different result | fix the source; the tool reports it as a FAIL |
| code that cannot be recompiled or replaced | the tool has nothing to act on | whatever it already produces |
| any operation the target has no exact equivalent for | ISA difference | document the tolerance you accept |

For these rows a tolerance is the correct contract, and a test that fails on a
last-ulp difference is testing the wrong thing.

---

## 2. Why the two machines *should* agree on arithmetic

* UltraSPARC FPU: IEEE 754 **binary64 registers**, round-to-nearest after *every*
  operation, 64-bit spills. No fused multiply-add hardware (except specialised VIS).
* x86-64 SSE2 scalar (`-mfpmath=sse`, the 64-bit default): identical rounding model,
  64-bit registers, per-operation rounding.

So plain `+ - * / SQRT` **must** match bit-for-bit as long as the compiler performs
the same operations in the same order. Which gives the four things that can still
break it:

### 2.1 FMA contraction (the #1 culprit)

GCC/gfortran default to `-ffp-contract=fast`. On any CPU with FMA (`-march=native`
on modern hardware) `a*b+c` becomes one fused operation = **one** rounding instead of
**two**. The SPARC reference always did two. Fix: `-ffp-contract=off` (in the audit
set), and `f77port normalize` splits any surviving `vfmadd*` back into `mul`+`add`.

### 2.2 80-bit x87 intermediates

If code is built `-m32`, or uses `long double` / `REAL*16`, or anyone passes
`-mfpmath=387`, intermediates are 80-bit and round differently. The SPARC reference
never had 80-bit doubles (only binary128 for `REAL*16`, which is a *different*
format again — see [`MANUAL.md` §7.3](MANUAL.md#73-real16--long-double)). Fix:
`-mfpmath=sse`, audit for `long double`/`REAL*16`, and `f77port compare` flags
any x87 mnemonic.

### 2.3 Vectorisation / reassociation

Allowing the compiler to vectorise a reduction reorders `(a+b)+c`. Both SPARC `-O`
(no `-xvector`) and the audit set (`-fno-tree-vectorize`, no `-ffast-math`) forbid it.
`f77port compare` flags any packed/vector FP op.

### 2.4 FTZ / DAZ

x86 can be told to flush denormals to zero (`FTZ`) and treat denormal inputs as zero
(`DAZ`). SPARC gradual-underflow behaviour is the IEEE default. If some library or
`-ffast-math` enabled FTZ, tiny values disappear. `f77port normalize` inserts an
MXCSR guard that clears both and forces round-to-nearest, restoring the caller's
control word on return.

---

## 3. Transcendentals: where the remaining deltas come from

`libm` and Sun's `libm9x`/`libsunmath` use different argument reduction and
polynomial kernels, so `exp`, `log`, `sin`, … can differ by 1–3 ulp per call. In an
iterative solver that is the dominant residual. Options, in order of effort:

1. **Accept it** with a measured tolerance (this is almost always correct).
2. **Route through the shim** (`f77port normalize --shims`) so all transcendental
   calls go through one place. `shims/sun_libm_shim.c` currently passes each call
   straight to glibc; edit that file to substitute a different kernel. Generated
   code does not change.
3. **Port the exact Sun kernel** for a specific call site if a test proves it matters.

---

## 4. `REAL*16` / `long double` (read this before using `--r8`/`-fdefault-real-*`)

* SPARC `REAL*16` = IEEE **binary128** (15-bit exponent, 112-bit mantissa).
* x86 `REAL*16` / `long double` = **80-bit x87 extended** padded to 16 bytes.

Same size, **different format** — values do not round-trip, and constants/arrays on
disk will be wrong. There is no flag that makes gfortran produce binary128. Audit
every `REAL*16`, `long double`, `_Q_*`, and `COMPLEX*32`; see [`MANUAL.md`
§7.3](MANUAL.md#73-real16--long-double) for the decision tree (usually: change to
`DOUBLE PRECISION`, or go through `libquadmath`/`__float128` shims if binary128
range is genuinely required).

Likewise, `-fdefault-real-8` / `-fdefault-integer-8` change **all** default
`REAL`/`INTEGER` widths. Only use them if the original build used `-r8`/`-i8`
(`f77port flags` warns whenever they are emitted).

---

## 5. The reproducibility flag set

```make
# Validation / equivalence build - closest to SPARC -g -O behaviour
FFLAGS_AUDIT = -O1 -g -ffp-contract=off -fno-fast-math -fno-tree-vectorize \
               -mfpmath=sse -march=x86-64 -std=legacy -fno-automatic \
               -finit-local-zero -ffixed-line-length-none -frecord-marker=4 \
               -fno-omit-frame-pointer
```

`-march=x86-64` (not `native`) deliberately disables FMA/AVX so the binary is
reproducible across machines. Switch to a `-O2 -march=native` *performance* build
only after the golden comparison passes, and re-verify it.

`-fno-automatic -finit-local-zero` are not numerics flags, but they matter just as
much: Sun `f77` made locals static and zero-filled, gfortran does not by default.
Uninitialised locals look exactly like floating-point drift ([`MANUAL.md`
§9](MANUAL.md#9-unexplained-delta)).

---

## 6. Quick decision table

| Observed delta | Likely cause | Check |
|---|---|---|
| ulp-level, everywhere | FMA contraction | `f77port compare` leak check |
| ulp-level, only where `exp/log/sin/pow/` `**` appear | libm kernel | shim or tolerance |
| large, only in specific files | different computation / `#ifdef` | ratio check on that file |
| grows with iterations, chaotic | amplification of any of the above | first divergent iteration |
| anything at `REAL*16`/`long double` sites | binary128 vs 80-bit | [`MANUAL.md` §7.3](MANUAL.md#73-real16--long-double) |
| identical at `-O0` but differs at `-O1` | UB / uninitialised / aliasing | `-fcheck=all`, valgrind |
---

## 6. Measured drift over long loops (why the tolerance is not the goal)

`tests/test_high_loop_drift.py` compiles one Fortran source three ways and compares
results after **10,000 iterations**:

| build | flags |
|---|---|
| `ref` | `-O1 -ffp-contract=off -fno-tree-vectorize -mfpmath=sse -march=x86-64` |
| `fma` | `-O2 -march=native -ffp-contract=fast` (the accidental build) |
| `split` | the `fma` listing after `f77port normalize` |

Routines and measured results on the validation machine (gfortran 16.2.1, x86-64):

| routine | expression | FMA result | reference result | drift |
|---|---|---|---|---|
| `ACCUM` | `s = s + x(i)` (REAL) | identical | identical | 0 |
| `ITERMAP` | `x = x*a + b` | `3161.4372651029848` | `3161.437265103702` | ~2.3e-13 rel, is `...2a01` vs `...302a` |
| `VERLET` | `x = x - d*dt` | identical | identical | 0 |

Three things this establishes:

1. **FMA contraction silently moves long-loop results.** `ITERMAP` differs from the
   second iteration onward; the gap grows with iteration count and is already
   ~2.3e-13 at 10k. That is *inside* 1e-6 for this map, but it is nonzero and
   compounding -- in a chaotic or longer-running loop it can and does exceed 1e-6.
2. **Subtractive loops are unaffected.** `VERLET` has no multiply-add, so no
   contraction is possible and every build agrees bit for bit. This is why
   per-file diagnosis matters: not every file is at risk.
3. **`split` is bit-identical to `ref`.** After normalization the long loop is
   indistinguishable from the two-rounding reference. The test asserts this
   directly, so it is a hard guarantee, not an empirical observation.

**Consequence for the port:** do not chase 1e-6 as the target. Aim for the audit
flag set (which yields bit-identical arithmetic), and treat 1e-6 as the fallback
tolerance for code you cannot recompile -- for example a third-party `.o` built with
FMA, or a transcendental-heavy path where only libm differs.
