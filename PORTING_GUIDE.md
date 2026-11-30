# PORTING GUIDE: Sun WorkShop `f77` (UltraSPARC v9 / Solaris) → `gfortran` + `gcc` (x86_64 RHEL 8)

> **Audience:** an AI coding agent or systems engineer executing the port.
> Work phase-by-phase. Do not skip Phase 0. Every phase has an exit criterion;
> do not proceed until it passes.

---

## 0. Orientation: what actually changes

| Axis | Source (UltraSPARC v9 / Solaris) | Target (x86_64 / RHEL 8) |
|---|---|---|
| CPU | SPARC v9, **big-endian**, RISC, register windows | x86_64, **little-endian**, CISC |
| Word model | LP64 (ILP32 for old `-m32` builds) | LP64 |
| Compiler | Sun WorkShop/Forte/Studio `f77` (and `f90`/`f95`), `cc` (Sun C) | `gfortran` (GCC 8.5+), `gcc` |
| Fortran dialect | F77 + Sun extensions (`STRUCTURE`/`RECORD`, `ENCODE`/`DECODE`, `Q` edit descriptors, `REAL*16`, `LOC()`, `SHORT`, `AUTOMATIC`, `STATIC`, `POINTER`-as-integer) | F77 subset + GNU extensions (`-std=legacy`), F90+ features available |
| Runtime libs | `libF77`, `libU77`, `libsunmath`, `libsunimath`, `libmvec` | `libgfortran`, `libquadmath`, `libm`, `libgomp` |
| C ABI | SPARC v9 ABI (args in `%o`/`%i` regs, 16-byte stack slots, register windows) | System V AMD64 ABI (args in `%rdi`…, 8-byte slots) |
| Fortran↔C name mangling | lowercase + **single trailing underscore** (`foo_`), 6-char external names historically significant | lowercase + single trailing underscore (`foo_`) — **same convention**, but no 6-char limit |
| `INTEGER` default | 32-bit (`-xtypemap=integer:64` changes this!) | 32-bit (default) |
| `REAL` default | 32-bit | 32-bit |
| `DOUBLE PRECISION` | 64-bit | 64-bit |
| `REAL*16` / `QUAD` | 128-bit (SPARC `long double` = 128-bit **binary128**) | `REAL*16` = x86-64 `long double` = 80-bit **x87 extended** (NOT binary128!) — see trap T-07 |
| `sizeof(long)` in C | 8 bytes | 8 bytes (same, LP64) |
| `time_t`, `off_t` | Solaris 64-bit variants | glibc 64-bit (RHEL 8 default) |
| File I/O | `libU77` record I/O, unformatted sequential | `libgfortran` — mostly compatible, byte-order issues on unformatted files |

**The three porting hazards that dominate this migration:**

1. **Endianness** — any binary file, unformatted I/O, byte-order assumptions in C
   (`union` type-punning, `char*` overlays of integers), and network/serialized data.
2. **Sun language extensions** — `STRUCTURE`/`RECORD`, `ENCODE`/`DECODE`, `LOC()`,
   `REAL*16`, `Q` format descriptors, `IMPLICIT NONE` placement quirks, `f77`
   accepting things the standard forbids.
3. **Sun libraries** — `libU77` (system calls from Fortran), `libF77` (runtime
   helpers), `libsunmath` (math), `libsunimath` (integer math), `libmvec`.

---

## 1. Phase 0 — Inventory (do this first)

### 1.1 Collect the build surface

```sh
# On the Solaris box (or from the source tarball):
find . -name '*.f' -o -name '*.f77' -o -name '*.for' -o -name '*.F' -o -name '*.ftn' \
     -o -name '*.c' -o -name '*.h' -o -name '*.s' -o -name '*.S' -o -name '*.il' \
     -o -name 'Makefile*' -o -name '*.mk' -o -name '*.sh' | sort > file-inventory.txt
grep -rln 'STRUCTURE\|RECORD\|ENCODE\|DECODE\|LOC(\|REAL\*16\|REAL\*8\|BYTE\|SHORT\|AUTOMATIC\|STATIC' --include='*.f*' . > extension-suspects.txt
grep -rln 'libU77\|libF77\|libsunmath\|libsunimath\|libmvec\|sunmath\|g77' . > sunlib-suspects.txt
grep -rln 'ENCODE\|DECODE\|Q,\|Q edit\|FORMAT.*Q' --include='*.f*' . > io-suspects.txt
```

### 1.2 Classify every source file

For each file record: dialect (F77 / F77+ext / F90 / C / asm), Sun extensions used,
I/O style (formatted / unformatted / direct / `ENCODE`/`DECODE`), and library deps.
This inventory drives the whole port. **An AI agent must produce this inventory as
a machine-readable table (CSV/JSON) before touching any code.**

### 1.3 Capture golden behavior on Solaris

Before porting, freeze a behavioral baseline:

- Build the Solaris version with `f77 -O2` (or whatever the production flags are).
- Run the full test suite / representative workloads; save **stdout, stderr, exit
  codes, and all output files** (including unformatted ones) as `golden/`.
- Record `md5` of every binary output file.
- If no test suite exists, **write characterization tests first** (Phase 2).

**Exit criterion:** `file-inventory.txt`, `extension-suspects.txt`, `sunlib-suspects.txt`,
and a `golden/` directory with recorded outputs exist.

---

## 2. Phase 1 — Toolchain and build skeleton on RHEL 8

### 2.1 Install compilers

```sh
# RHEL 8 AppStream default (GCC 8.5):
sudo dnf install gcc gcc-gfortran gcc-c++ make gdb valgrind

# Or newer via toolset (recommended for better Fortran diagnostics):
sudo dnf install gcc-toolset-12-gcc gcc-toolset-12-gcc-gfortran
scl enable gcc-toolset-12 bash   # or source /opt/rh/gcc-toolset-12/enable
```

Verify:

```sh
gfortran --version   # must be >= 8.5
gcc --version
```

### 2.2 Baseline compiler flags

Start every Fortran file with these flags; tighten later:

```make
FC      = gfortran
FFLAGS  = -std=legacy -fno-automatic -finit-local-zero -fbacktrace \
          -fno-range-check -ffixed-line-length-none -frecord-marker=4 \
          -Wall -Wno-unused-variable -Wno-unused-dummy-argument
CC      = gcc
CFLAGS  = -O2 -g -fno-strict-aliasing -std=gnu89 -Wall
LDFLAGS =
LDLIBS  = -lm
```

Flag rationale (see `FLAG_MAPPING.md` for the full table):

- `-std=legacy` — accepts F77-isms gfortran would otherwise reject (e.g. `DO`
  loops terminating on a labeled statement, out-of-order statements, `EQUIVALENCE`
  abuse). **Use this for the initial port; tighten to `-std=f77` later.**
- `-fno-automatic` — makes locals `SAVE`d (static), matching Sun `f77` default
  behavior where locals were static unless `AUTOMATIC`. **Critical for correctness
  of code that relies on locals persisting across calls.**
- `-finit-local-zero` — zero-initializes static locals (Sun `f77` zero-filled BSS;
  gfortran leaves statics uninitialized in some cases).
- `-ffixed-line-length-none` — Sun `f77` allowed long lines in practice; remove
  the 72-column truncation hazard.
- `-frecord-marker=4` — unformatted sequential record markers are 4-byte by
  default in gfortran; **verify against your Solaris files** (Sun used 4-byte too,
  but confirm — see trap T-03).
- `-fno-range-check` — suppresses runtime range errors on things like
  `CHARACTER*1` holding values > 127 or `INTEGER` overflow in constant exprs that
  Sun tolerated. Remove once code is clean.
- `-fno-strict-aliasing` in C — legacy C code type-puns through pointers; GCC's
  optimizer at `-O2` will otherwise break it.

### 2.3 Makefile migration strategy

Do **not** rewrite the build system. Transform it mechanically:

1. Replace `f77` → `$(FC)`, `cc` → `$(CC)`.
2. Replace Sun flags per `FLAG_MAPPING.md`.
3. Replace `libF77 libU77 libsunmath libsunimath` with the Linux equivalents
   (usually nothing, or `-lquadmath`, or ported shims — Phase 3).
4. Remove `-lsocket -lnsl -lelf -ldl` unless the code actually uses sockets/NSS
   (then keep `-lsocket -lnsl` equivalents: on glibc these are in `libc`, so the
   flags become no-ops and can be dropped).
5. Keep the object/archive layout identical so diffs stay reviewable.

**Exit criterion:** `make` runs to completion producing object files (link errors
are acceptable at this stage; compile errors are not — fix them now).

---

## 3. Phase 2 — Mechanical source transformation

Apply these transformations in order. Each is independently verifiable.

### 3.1 Fixed-form source

- Keep `.f` files fixed-form. gfortran auto-detects fixed form from `.f`/`.for`/`.f77`.
- If Sun code uses tabs for indentation: gfortran treats tab as moving to column 7
  (like `f77` did) — usually fine. If not, run `expand` or add `-ffixed-line-length-none`.
- Continuation lines: Sun `f77` allowed a non-blank in column 6 as continuation
  marker; gfortran requires any non-blank/non-zero in col 6 — compatible.
- **Statement labels** beyond 99999: Sun allowed 5-digit labels; gfortran allows
  up to 99999 — fine.

### 3.2 `IMPLICIT` and typing

- Sun `f77` defaulted `IMPLICIT NONE` off (like standard F77). gfortran same.
- If code uses `IMPLICIT REAL*8 (A-H,O-Z)` — works in gfortran with `-std=legacy`.
- `BYTE` type: gfortran supports `BYTE` as `INTEGER(KIND=1)` with `-std=legacy`.
- `SHORT` / `INTEGER*2`: supported (`INTEGER(KIND=2)`).
- `INTEGER*1`, `INTEGER*2`, `INTEGER*8`: all supported.

### 3.3 Sun extensions → standard/GNU equivalents

| Sun `f77` construct | gfortran replacement | Notes |
|---|---|---|
| `STRUCTURE /name/ ... END STRUCTURE` + `RECORD /name/ var` | Fortran 90 `TYPE`/`TYPE()` | Mechanical rewrite; see `SOLARIS_TRAPS.md` T-05 |
| `ENCODE(n, fmt, buf) list` | `WRITE(buf, fmt) list` (internal file) | `buf` must be `CHARACTER` |
| `DECODE(n, fmt, buf) list` | `READ(buf, fmt) list` (internal file) | same |
| `LOC(var)` | `LOC()` GNU extension works in gfortran, or use `ISO_C_BINDING` `C_LOC` | Prefer `C_LOC` for new code |
| `REAL*16` / `REAL(KIND=16)` | **NOT binary128 on x86!** = 80-bit x87 | Trap T-07 — audit every use |
| `Q` edit descriptor (quad output) | `ES25.16E3` or `B`/`O`/`Z` as needed | gfortran has no `Q` |
| `AUTOMATIC` / `STATIC` statements | `-fno-automatic` global, or `SAVE` attribute | |
| `%VAL(x)`, `%REF(x)` in CALL | `ISO_C_BINDING` or gfortran `%VAL`/`%REF` GNU extensions | GNU supports `%VAL`/`%REF`/`%LOC` in `CALL` |
| `NAMELIST` (Sun variant) | Standard `NAMELIST` | Mostly compatible |
| `f77` `iargc()`/`getarg()` | `COMMAND_ARGUMENT_COUNT()`/`GET_COMMAND_ARGUMENT()` or GNU `iargc`/`getarg` | GNU provides both |
| `etime`, `dtime`, `second` (libU77) | `CPU_TIME` intrinsic or ported shim | |
| `system()` (libU77) | `CALL SYSTEM` GNU extension or `EXECUTE_COMMAND_LINE` | |
| `getenv`, `getlog`, `hostnm`, `idate`, `time`, `etime` (libU77) | Ported shims or intrinsics — see `SOLARIS_TRAPS.md` T-09 | |
| `IBITS`, `BTEST`, `ISHFT` etc. | Identical in gfortran | |
| `DFLOAT(x)` | `DBLE(x)` or `REAL(x, KIND=8)` | gfortran accepts `DFLOAT` with `-std=legacy` |
| `DREAL`, `DFLOAT`, `SNGL` | Supported | |
| Hollerith constants (`4HABCD`) | Supported with `-std=legacy` | |
| `ASSIGN`/`ASSIGNED GOTO` | Supported with `-std=legacy` | Deprecated; works |
| `PAUSE` statement | Supported (prints + waits) | Replace with `READ`/`STOP` eventually |

### 3.4 C code transformation

- Sun `cc` accepted K&R definitions and implicit `int`. Compile with `-std=gnu89`
  initially; fix warnings later.
- `long` is 8 bytes on both (LP64) — but **`long double` differs**: SPARC = 128-bit
  binary128, x86_64 = 80-bit x87 extended. Audit all `long double` usage (trap T-07).
- `union` type-punning and `char*` overlays: add `-fno-strict-aliasing` (already in
  baseline) or fix properly with `memcpy`.
- Sun-specific headers (`<sys/…>`, `<alloca.h>`, `<sunmath.h>`): replace per
  `SOLARIS_TRAPS.md`.
- Inline SPARC asm (`.il` files, `asm()` blocks): **must be rewritten** — see
  Phase 5.

### 3.5 Compile-fix loop (mechanical)

```sh
# For each file, iterate:
gfortran -std=legacy -fno-automatic -finit-local-zero -ffixed-line-length-none \
         -fno-range-check -c foo.f -o foo.o 2>&1 | tee logs/foo.log
```

Classify every diagnostic:
1. **Syntax rejected** → apply §3.3 mapping.
2. **Type mismatch in CALL/external** → add explicit `EXTERNAL`/type decls (gfortran
   is stricter than `f77` about calling undeclared externals).
3. **Unsupported extension** → rewrite per §3.3.
4. **Warning only** → record; fix in Phase 6.

**Exit criterion:** every `.f`/`.c` compiles to an object file with zero errors.

---

## 4. Phase 3 — Library porting

### 4.1 `libU77` (Fortran system-call interface)

Sun's `libU77` provided `GETENV`, `SYSTEM`, `TIME`, `ETIME`, `IDATE`, `HOSTNM`,
`GETLOG`, `SIGNAL`, `ALARM`, `SLEEP`, `FDATE`, `GMTIME`, `LTIME`, `STAT`, `LSTAT`,
`FSTAT`, `GETCWD`, `GETPID`, `KILL`, `LINK`, `UNLINK`, `RENAME`, `ERRSNS`, `IERRNO`,
`ABORT`, `FLUSH`, `FTELL`, `FSEEK`, `REWIND` variants, `SHORT` conversions, etc.

**Strategy:** write a `libu77_shim` Fortran file implementing the subset actually
used (from `sunlib-suspects.txt`). Most map to:

- GNU intrinsics: `GET_ENVIRONMENT_VARIABLE`, `EXECUTE_COMMAND_LINE`, `CPU_TIME`,
  `DATE_AND_TIME`, `SYSTEM_CLOCK`, `GET_COMMAND_ARGUMENT`.
- `ISO_C_BINDING` wrappers around libc: `getenv(3)`, `system(3)`, `getcwd(3)`,
  `getpid(3)`, `stat(3)`, `fseek(3)/ftell(3)`, `time(3)`, `gmtime(3)`, `localtime(3)`.
- gfortran intrinsics: `FLUSH`, `FSEEK`/`FTELL` are not intrinsics — implement via
  `ISO_C_BINDING` to libc, or use gfortran's `FSEEK`/`FTELL` GNU extensions
  (gfortran does provide `FSEEK`, `FTELL`, `FGETC`, `FPUTC`, `FGET`, `FPUT`,
  `FREAD`, `FWRITE`, `SRAND`, `IRAND`, `RAND`, `TIME`, `HOSTNM`, `GETLOG`,
  `GETCWD`, `GETPID`, `SYSTEM`, `KILL`, `SIGNAL`, `ALARM`, `SLEEP`, `ETIME`,
  `DTIME`, `SECOND`, `IDATE`, `FDATE`, `GMTIME`, `LTIME`, `STAT`, `LSTAT`,
  `FSTAT`, `ERRSNS`, `IERRNO`, `ABORT`, `LINK`, `UNLINK`, `RENAME`, `TSTAT`,
  `TTYNAM`, `GETGID`, `GETUID`, `UMASK`, `GETARG`, `IARGC`, `IRAND`, `LSTAT` —
  **gfortran ships a large U77-compatible intrinsic set**). Verify with:

```sh
gfortran -c -std=legacy /dev/null -o /dev/null  # sanity
# Check availability:
echo 'call system("true")' | gfortran -std=legacy -x f77 - -o /tmp/t && /tmp/t
```

**Key point for the agent:** gfortran's GNU intrinsics cover ~90% of `libU77`.
Only port what the grep inventory shows is actually referenced. Link with
`-lquadmath` if quad math is needed; no `-lU77` equivalent exists.

### 4.2 `libF77` (F77 runtime helpers)

Sun's `libF77` contained string-handling (`s_copy`, `s_cat`, `s_cmp`), `pow_ii`,
`pow_dd`, `iargc`/`getarg`, and misc. **gfortran's `libgfortran` provides all of
these internally** — do not port `libF77`; just delete the dependency. If the code
calls `s_copy`/`s_cat` directly (rare), replace with standard character assignment
and concatenation.

### 4.3 `libsunmath` / `libsunimath`

Sun math library: `slog`, `sexp`, `ssin`, `scos`, `spow`, `atan2f`, `ieee_*`
handlers, `quiet_nan`, `signaling_nan`, `unordered`, `ieee_real`, `irand`,
`random`/`random_number` predecessors, `drem`, `remainder`, `scalb`, `logb`,
`nextafter`, `copysign`, `rint`, `nearbyint`, `unordered`, `finite`, `isnan`,
`class` (FP classification), `sunmath` quad functions (`_Q_*`).

**Strategy:**
- Most map to C99 `<math.h>` / `<fenv.h>` / `<float.h>` (RHEL 8 glibc has them all).
- IEEE exception handling (`ieee_handler`, `ieee_flags`, `sunmath`'s
  `fp_*`): replace with `ISO_FORTRAN_ENV`/`IEEE_ARITHMETIC` (F2003, gfortran
  supports) or C `<fenv.h>` wrappers.
- Quad (`_Q_*`) functions: use `libquadmath` (`__float128`, `quadmath_snprintf`,
  `sinq`, `expq`, …) — but note this is binary128, matching SPARC `REAL*16`
  semantics better than gfortran's `REAL*16` (80-bit). See trap T-07.
- `libsunimath` integer-math helpers (`llabs`-style, 64-bit multiply/divide
  helpers): on x86_64 these are native — delete calls or map to standard
  `IAND`/`IOR`/`IEOR`/`ISHFT`/`IBITS` intrinsics.

### 4.4 BLAS/LAPACK/other third-party

- If the Solaris build used Sun Performance Library (`libsunperf`, `-xlic_lib=sunperf`),
  replace with reference BLAS/LAPACK or OpenBLAS on RHEL 8:
  `sudo dnf install openblas-devel lapack-devel`.
- Symbol-name compatibility: Sun Performance Library used the same
  lowercase+underscore mangling as reference BLAS — drop-in.

**Exit criterion:** all library symbols referenced by the objects resolve at link
time (use `nm -u` on objects to enumerate undefined symbols and map each one).

---

## 5. Phase 4 — Link and first run

### 5.1 Link line

```make
$(FC) $(FFLAGS) -o prog $(OBJS) $(LDLIBS) -lm -lquadmath
```

- Link with `gfortran` (not `gcc`) as the driver so `libgfortran` is pulled in.
- If C `main()` calls Fortran: link with `gfortran` anyway, or add `-lgfortran` explicitly.
- If Fortran `PROGRAM` calls C: link with `gfortran`; C objects just join `$(OBJS)`.

### 5.2 Undefined-symbol triage

```sh
nm -u *.o | sort -u > undefined.txt
# For each symbol, classify: Fortran runtime (ignore), C lib (add -l), Sun lib (port), app (missing object)
```

### 5.3 First run

Run against the smallest golden test. Compare stdout byte-for-byte with `golden/`.
Expect failures from: endianness (binary files), uninitialized memory, `REAL*16`,
and record-marker mismatches. Debug in that order.

**Exit criterion:** program links and starts; at least one golden test executes
(even if output differs).

---

## 6. Phase 5 — Architecture-specific code

### 6.1 SPARC assembly / inline asm

Any `.s`, `.il`, or `asm()` blocks are SPARC-only and **must be rewritten**:

- If it's a performance kernel: rewrite in portable C or intrinsics; let GCC
  vectorize (`-O2 -march=native`).
- If it's a byte-swap / endian helper: rewrite using `__builtin_bswap32/64` or
  explicit shifts — and **re-evaluate whether it's still needed** (x86 is
  little-endian; the swap logic may need to be inverted or removed — trap T-01).
- If it's a register-window / trap / `ta` instruction usage: delete; it has no
  Linux x86 equivalent.

### 6.2 Endianness audit (mandatory)

```sh
grep -rn 'BYTE\|CHARACTER\*1\|EQUIVALENCE\|union\|char \*\|memcpy\|htonl\|ntohl\|htons\|ntohs' --include='*.f*' --include='*.c' --include='*.h' .
```

For each hit, determine whether it:
1. Serializes/deserializes binary data (files, sockets) → needs endian handling.
2. Type-puns for FP tricks (fast inverse sqrt, bit manipulation) → verify on x86.
3. Is harmless string work → ignore.

**Unformatted Fortran files written on SPARC are big-endian.** Options:
(a) convert files once with a byte-swap tool, (b) add swap-on-read code, or
(c) regenerate the files. Choose per file; document the choice.

### 6.3 `long double` / `REAL*16` (trap T-07)

```sh
grep -rn 'REAL\*16\|REAL(KIND=16)\|long double\|_Q_\|__float128' .
```

Every hit needs a decision:
- **Needs binary128 precision** (matches SPARC behavior) → use `__float128` in C
  / `REAL(KIND=16)` is WRONG; use `ISO_C_BINDING` `C_FLOAT128`? (gfortran has
  no native binary128 kind; use `libquadmath` via C shims, or
  `-fdefault-real-16`? NO — that changes all reals). Practical approach: define
  `INTEGER, PARAMETER :: qp = SELECTED_REAL_KIND(33, 4931)` — gfortran maps this
  to `REAL(16)` = 80-bit on x86, which FAILS the range test (max exponent 4931
  requires binary128). So: **port the quad math through C `__float128` shims**,
  or accept 80-bit precision if the algorithm tolerates it (verify numerically
  against golden).
- **Only needs double** → change to `REAL*8`/`DOUBLE PRECISION`.
- **Storage only** (arrays on disk) → keep width but handle endianness.

### 6.4 Alignment and struct layout

SPARC v9 requires 8-byte alignment for doubles; x86-64 tolerates unaligned but
**struct padding differs** between SPARC ABI and SysV AMD64 ABI in some cases
(bitfields, `long double` members). If C structs are written to disk or shared
with Fortran `EQUIVALENCE`/`COMMON`, verify layout:

```c
#include <stddef.h>
#include <stdio.h>
/* compile on both platforms and diff the output */
printf("sizeof=%zu\n", sizeof(struct foo));
printf("off_bar=%zu\n", offsetof(struct foo, bar));
```

**Exit criterion:** no SPARC asm remains; endianness audit complete with a
documented decision per file; `REAL*16` audit complete with a decision per site.

---

## 7. Phase 6 — Numerical validation and hardening

### 7.1 Golden-output comparison

Run the full golden suite. For each test classify diffs:

1. **Byte-identical** → done.
2. **Floating-point last-bit diffs** → expected (different FP hardware, x87 80-bit
   intermediates vs SPARC fused multiply-add differences). Establish tolerance:
   relative error ≤ 1e-13 for double, ≤ 1e-6 for single, or match the app's own
   tolerance. Consider `-ffp-contract=off` to disable FMA contraction if SPARC
   results were non-fused.
3. **Large diffs** → real bug: endianness, uninitialized memory, `REAL*16`, or
   undefined behavior. Debug with `valgrind` and `-fcheck=all` (below).

### 7.2 Debug hardening pass

Rebuild with sanitizers and checks; run the suite; fix everything found:

```make
FFLAGS_DEBUG = -std=legacy -fno-automatic -finit-local-zero -ffixed-line-length-none \
               -g -O0 -fcheck=all -fbacktrace -ffpe-trap=invalid,zero,overflow \
               -Wall -Wextra -Wconversion-extra
CFLAGS_DEBUG = -g -O0 -fsanitize=address,undefined -fno-omit-frame-pointer -Wall -Wextra
```

Common findings and fixes:
- **Uninitialized locals** (Sun `f77` static locals were zeroed; gfortran with
  `-fno-automatic` + `-finit-local-zero` matches — but `-finit-local-zero` only
  covers some cases; explicit `SAVE` + initialization is safer).
- **Array out-of-bounds** (Sun didn't check; `-fcheck=bounds` will).
- **`EQUIVALENCE`/`COMMON` size mismatches** between compilation units — gfortran
  doesn't catch these; audit `COMMON` blocks manually (same order, same types,
  same sizes across all files).
- **Passing wrong arg types through `CALL`** — add explicit interface or type
  declarations.

### 7.3 Optimization

Once clean at `-O0`, move to `-O2`. If results change between `-O0` and `-O2`:
uninitialized memory or strict-aliasing violation. Fix the code; do not paper over
with `-O0` in production. Consider `-O2 -march=native -mtune=native` for the
deployment hardware.

### 7.4 Fortran-C interop verification

For every mixed-language call boundary, verify against `ABI_AND_LINKAGE.md`:
- Name mangling matches (`foo` ↔ `foo_`).
- Argument types match exactly (especially `INTEGER` vs `INTEGER*8`, `REAL` vs
  `DOUBLE PRECISION`).
- Pass-by-reference semantics (Fortran passes everything by reference; C must use
  pointers).
- Character arguments: Fortran appends hidden `length` arguments at the end of the
  arg list (after all visible args) — Sun `f77` and gfortran both do this, but
  verify order for calls mixing char and non-char args.

**Exit criterion:** full golden suite passes within documented tolerances; debug
build runs clean under `-fcheck=all` and ASan/UBSan.

---

## 8. Phase 7 — Cleanup and modernization (optional but recommended)

1. Tighten `-std=legacy` → `-std=f77` (or `f95`) file-by-file; fix what breaks.
2. Remove `-fno-range-check`, `-fno-automatic` where code doesn't rely on them
   (prove with tests).
3. Replace `EQUIVALENCE`/`COMMON` with modules/derived types where touched.
4. Add `-Wall -Wextra` clean-up.
5. Document the port in `PORTING_NOTES.md` (what was changed and why).

---

## 9. Quick-reference: the 10 most likely breakages

1. **Unformatted file endianness** — SPARC big-endian files on x86 little-endian.
2. **`REAL*16` silently becoming 80-bit** — precision/range loss vs SPARC binary128.
3. **`-fno-automatic` missing** — locals that were static under Sun `f77` become
   stack garbage under gfortran defaults.
4. **`STRUCTURE`/`RECORD` syntax** — not supported; must become `TYPE`.
5. **`ENCODE`/`DECODE`** — must become internal `READ`/`WRITE`.
6. **`libU77` calls** — no `-lU77`; use gfortran GNU intrinsics or shims.
7. **`Q` edit descriptors** — unsupported.
8. **`long double` in C** — 128-bit on SPARC vs 80-bit on x86.
9. **SPARC inline asm / `.il` files** — must be rewritten.
10. **Record markers in unformatted sequential I/O** — verify 4-byte vs 8-byte
    (`-frecord-marker=4` matches Sun; confirm with a hexdump of a golden file).

---

## 10. Agent execution protocol

When an AI agent executes this port:

1. **Never edit code without the Phase 0 inventory in hand.**
2. **One transformation class at a time** (e.g. all `ENCODE`→internal-WRITE first),
   compiling after each class.
3. **Keep diffs minimal and mechanical** — no opportunistic refactoring.
4. **Every behavioral change needs a test** — add characterization tests before
   touching anything ambiguous.
5. **Record every decision** (especially endianness and `REAL*16` choices) in
   `PORTING_NOTES.md`.
6. **Run the golden suite after every phase.** A regression halts the port until
   fixed.
7. **When unsure about a Sun extension's semantics, consult the Sun `f77` manual**
   (Fortran User's Guide, WorkShop 6/ Forte 6 era) — do not guess.