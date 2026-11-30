# SOLARIS / SPARC TRAPS: specific code patterns and their Linux x86_64 fixes

Each trap has: **ID**, symptom, detection grep, and fix. Reference these IDs from
`PORTING_NOTES.md` when recording decisions.

---

## T-01 — Endianness (big → little)

**Symptom:** binary files read as garbage; byte-swapped integers; corrupted
unformatted I/O; network protocol failures.

**Detection:**
```sh
grep -rn 'EQUIVALENCE\|BYTE\|CHARACTER\*1\|union\|char \*\|memcpy\|htonl\|ntohl\|htons\|ntohs\|read(\|write(\|fread\|fwrite' --include='*.f*' --include='*.c' --include='*.h' .
```

**Analysis per hit:**
1. Unformatted Fortran `READ`/`WRITE` of `INTEGER`/`REAL` arrays to files → files
   are big-endian. Options: (a) convert files once with a byte-swap tool,
   (b) swap on read/write in code, (c) regenerate files.
2. C `char*` overlays of integers/floats → byte order assumptions break.
3. `htonl`/`ntohl` usage → already portable (these are the endian helpers); verify
   they're used at every serialization boundary.
4. Hollerith/`CHARACTER` overlays of numbers → byte order matters.

**Fix patterns:**
```c
/* C: portable byte swap */
#include <stdint.h>
static inline uint32_t bswap32(uint32_t x) { return __builtin_bswap32(x); }
```
```fortran
! Fortran: swap 4-byte integers in place
      SUBROUTINE SWAP4(A, N)
      INTEGER N, I, T
      INTEGER*1 A(4,N), B(4)
      DO 10 I = 1, N
        B(1) = A(4,I); B(2) = A(3,I); B(3) = A(2,I); B(4) = A(1,I)
        A(1,I) = B(1); A(2,I) = B(2); A(3,I) = B(3); A(4,I) = B(4)
   10 CONTINUE
      END
```

**Decision record:** for each binary file format, document: convert-once / swap-on-read / regenerate.

---

## T-02 — Uninitialized locals (Sun static vs gfortran stack)

**Symptom:** values that "should" be zero or persist across calls are garbage;
results differ between runs.

**Cause:** Sun `f77` made locals static (in BSS, zero-filled) by default. gfortran
default is stack-allocated (uninitialized). Code that relies on locals persisting
across calls (implicit `SAVE`) breaks.

**Fix:** compile with `-fno-automatic -finit-local-zero` (baseline flags). For
critical variables, add explicit `SAVE` and initialization:
```fortran
      SUBROUTINE S
      INTEGER COUNT
      SAVE COUNT
      DATA COUNT /0/
```

**Detection:** `-fcheck=all` + valgrind; or `-Wuninitialized` at `-O2`.

---

## T-03 — Unformatted record markers

**Symptom:** unformatted sequential files fail to read; "record marker" errors.

**Cause:** Sun `f77` used 4-byte record markers (leading and trailing). gfortran
default is also 4-byte, but **verify** — some Sun modes used 8-byte markers for
large records.

**Detection:**
```sh
hexdump -C golden_file.dat | head -20
# Look at first 4 bytes: if it's a small integer (record length), markers are 4-byte.
```

**Fix:** `-frecord-marker=4` (matches Sun). If files were written with 8-byte
markers, use `-frecord-marker=8`. If mixing, convert files.

---

## T-04 — `ENCODE` / `DECODE`

**Symptom:** `ENCODE`/`DECODE` statements rejected by gfortran.

**Fix:** internal (character) files:
```fortran
! Sun:
      ENCODE(20, 100, BUF) I, X
! gfortran:
      WRITE(BUF, 100) I, X
! where BUF is CHARACTER*20 (or CHARACTER*(*) with sufficient length)

! Sun:
      DECODE(20, 100, BUF) I, X
! gfortran:
      READ(BUF, 100) I, X
```

**Note:** `ENCODE`/`DECODE` used a numeric length; internal files use the
`CHARACTER` variable's declared length. Ensure they match.

---

## T-05 — `STRUCTURE` / `RECORD` / `UNION` / `MAP`

**Symptom:** `STRUCTURE /name/ ... END STRUCTURE`, `RECORD /name/ var`,
`UNION`/`MAP` rejected.

**Fix:** Fortran 90 derived types:
```fortran
! Sun:
      STRUCTURE /POINT/
        REAL X, Y
        INTEGER FLAGS
      END STRUCTURE
      RECORD /POINT/ P
! gfortran:
      TYPE POINT
        REAL X, Y
        INTEGER FLAGS
      END TYPE
      TYPE(POINT) P
```

`UNION`/`MAP` (overlay) → `EQUIVALENCE` or `SELECT CASE` on a tag, or C `union`
via `ISO_C_BINDING`. Mechanical rewrite; keep field names identical.

**Access syntax:** `P.X` works in both (Sun `RECORD` and F90 `TYPE` use `%` or `.`
— Sun accepted `.`, gfortran `TYPE` requires `%`). **Replace `.` with `%` in
record field access.**

---

## T-06 — `Q` edit descriptor and quad I/O

**Symptom:** `FORMAT(..., Q25.16)` or `Q` descriptor rejected.

**Fix:** gfortran has no `Q`. Use `ES`/`E`/`G` with enough width, or write quad
values via `libquadmath`'s `quadmath_snprintf` through a C shim. If the output is
only for human inspection, `E25.16E3` (double) is usually acceptable — verify
against golden output.

---

## T-07 — `REAL*16` / `long double` precision mismatch

**Symptom:** precision loss, overflow at ~1e308 instead of ~1e4932, NaN handling
differences, `REAL*16` arrays on disk with wrong width.

**Cause:** SPARC `REAL*16` = IEEE binary128 (113-bit mantissa, 15-bit exponent).
x86_64 `REAL*16`/`long double` = x87 80-bit extended (64-bit mantissa, 15-bit
exponent) stored in 16 bytes. **Same size, different format.**

**Detection:**
```sh
grep -rn 'REAL\*16\|REAL(KIND=16)\|long double\|_Q_\|__float128\|COMPLEX\*32' .
```

**Decision tree per site:**
1. **Needs binary128 range/precision** (values > 1e308, or > 15 significant digits
   matter) → port through C `__float128` + `libquadmath` shims:
   ```c
   /* quad_shim.c */
   #include <quadmath.h>
   void qadd_(long double *a, long double *b, long double *c) {
       __float128 qa = *a, qb = *b;   /* careful: long double is 80-bit here */
       /* better: pass __float128* directly via ISO_C_BINDING C_FLOAT128? */
   }
   ```
   Practical approach: change the Fortran kind to a C-interoperable quad via
   `ISO_C_BINDING`'s `C_FLOAT128` (gfortran ≥ 8 supports `C_FLOAT128`? —
   verify; if absent, use `__float128` arrays in C and pass as `TYPE(C_PTR)`).
   Simpler: keep `REAL*16` storage but do all math in C `__float128` shims.
2. **Only needs double precision** → change to `DOUBLE PRECISION` / `REAL*8`.
3. **Storage only** (disk arrays) → keep 16-byte width, handle endianness, but
   note values written by SPARC binary128 cannot be read as x87 80-bit — convert
   the files.
4. **Tolerable precision loss** (algorithm is robust) → keep `REAL*16` as 80-bit,
   verify numerically against golden.

**C `long double`:** same issue. Replace with `double` or `__float128` per above.

---

## T-08 — Hidden character-length argument type

**Symptom:** C routines callable from Fortran with `CHARACTER` args read garbage
lengths; buffer overruns.

**Cause:** Sun `f77` passed hidden lengths as `INTEGER` (4 bytes). gfortran passes
`size_t` (8 bytes on x86_64).

**Fix:** in the C prototype, declare hidden lengths as `size_t` (or `unsigned long`):
```c
extern void show_(char *msg, size_t msg_len);   /* gfortran */
/* was: extern void show_(char *msg, int msg_len);  Sun f77 */
```

---

## T-09 — `libU77` calls

**Symptom:** undefined references to `getenv_`, `system_`, `time_`, `etime_`,
`idate_`, `hostnm_`, `getlog_`, `signal_`, `alarm_`, `sleep_`, `fdate_`,
`gmtime_`, `ltime_`, `stat_`, `lstat_`, `fstat_`, `getcwd_`, `getpid_`, `kill_`,
`link_`, `unlink_`, `rename_`, `errsns_`, `ierrno_`, `abort_`, `flush_`, `ftell_`,
`fseek_`, `short_`, `irand_`, `rand_`, `srand_`, `second_`, `dtime_`, `tstat_`,
`ttyname_`, `getgid_`, `getuid_`, `umask_`, `getarg_`, `iargc_`.

**Fix:** gfortran provides GNU intrinsics with these exact names (link with
`gfortran` and they resolve). Verify each with:
```sh
echo 'call system("true")' | gfortran -std=legacy -x f77 - -o /tmp/t && /tmp/t
```
For any not provided, write a shim in Fortran using `ISO_C_BINDING` to libc.

**Note:** `etime`/`dtime` semantics differ (Sun returned CPU time in seconds and
fraction). gfortran's `ETIME` returns wall+user+system array — check call sites.

---

## T-10 — SPARC assembly / inline asm / `.il` files

**Symptom:** `.s`, `.il`, `asm()` blocks fail to assemble; `ta`, `save`,
`restore`, `%o0`, `%g1` references.

**Fix:** rewrite in portable C. Categories:
- Byte-swap helpers → `__builtin_bswap32/64` (and re-evaluate need — T-01).
- Performance kernels → plain C + `-O3 -march=native`; let GCC vectorize.
- Cycle counters (`rd %tick`) → `clock_gettime(CLOCK_MONOTONIC)` or `__rdtsc()`.
- Memory barriers (`membar`) → `__sync_synchronize()` / `atomic_thread_fence`.
- Register-window / trap usage → delete (no equivalent).

---

## T-11 — `libsunmath` / `libsunimath` / `libsunperf`

**Symptom:** undefined refs to `slog_`, `sexp_`, `ssin_`, `scos_`, `spow_`,
`ieee_handler_`, `ieee_flags_`, `quiet_nan_`, `signaling_nan_`, `unordered_`,
`rint_`, `nearbyint_`, `copysign_`, `scalb_`, `logb_`, `nextafter_`, `drem_`,
`remainder_`, `finite_`, `isnan_`, `class_`, `_Q_*`, `irand_`, `random_`, or
`dgemm_`/`dgesv_` (Sun Performance Library).

**Fix:**
- IEEE handling → `IEEE_ARITHMETIC` module (F2003) or C `<fenv.h>` shims.
- Math functions → C99 `<math.h>` (glibc has them all).
- Quad (`_Q_*`) → `libquadmath` (`__float128`).
- `libsunimath` → native x86_64 integer ops; delete calls.
- Sun Performance Library → OpenBLAS/LAPACK (`dnf install openblas-devel lapack-devel`).

---

## T-12 — `COMMON` block mismatches

**Symptom:** data corruption between compilation units; values "randomly" wrong.

**Cause:** Sun `f77` didn't enforce `COMMON` consistency. Files may declare the
same block with different types/orders/sizes.

**Detection:** extract every `COMMON` declaration and diff:
```sh
grep -rn 'COMMON' --include='*.f*' . | sort
```

**Fix:** make all declarations identical (same order, types, sizes). Add a
comment header block to each. Consider converting to a Fortran 90 module (Phase 7).

---

## T-13 — `EQUIVALENCE` byte overlays

**Symptom:** wrong values after port; endian-dependent behavior.

**Cause:** `EQUIVALENCE` between `INTEGER` and `CHARACTER*1`/`BYTE` arrays is
endian-sensitive (T-01). Also, gfortran may place `EQUIVALENCE`'d variables
differently in memory than Sun (alignment).

**Fix:** audit every `EQUIVALENCE`; replace byte-overlay tricks with `TRANSFER`
intrinsic or C `memcpy` shims. Verify with golden tests.

---

## T-14 — `f77` accepted non-standard syntax

**Symptom:** gfortran rejects: out-of-order statements, `DO` loops ending on
non-`CONTINUE` labels, missing `PROGRAM` statement, `ENTRY` in odd places,
multiple `ENTRY` with inconsistent args, `PAUSE`, `ASSIGN`/`ASSIGNED GOTO`,
Hollerith in non-`DATA` contexts, `DIMENSION` after `EQUIVALENCE`, etc.

**Fix:** `-std=legacy` accepts most. For what it still rejects, fix the syntax
mechanically (move statements, add `CONTINUE`, add `PROGRAM`). Do not change
semantics.

---

## T-15 — `BYTE` / `LOGICAL*1` / `INTEGER*1` signedness

**Symptom:** values > 127 become negative (or vice versa); character handling
breaks.

**Cause:** Sun `BYTE` was signed. gfortran `BYTE` = `INTEGER(KIND=1)` is signed
too — but `CHARACTER` overlays and C `char` (signed on x86 by default, unsigned
on SPARC!) differ. **SPARC `char` is unsigned by default; x86 `char` is signed.**

**Fix:** compile C with `-funsigned-char` if the code relies on unsigned `char`,
or fix the code to use `unsigned char` explicitly. Audit `char` arrays holding
byte values > 127.

---

## T-16 — `time_t` / `TIME()` / date routines

**Symptom:** wrong dates; year 2038 issues (not on LP64); `IDATE` order differs.

**Cause:** Sun `IDATE` returned (month, day, year) with year as 2-digit or
year-since-1900 depending on version. gfortran `IDATE` returns (day, month, year)
with 4-digit year. **Argument order differs!**

**Fix:** check every `IDATE` call site; reorder args to gfortran's
`(day, month, year)` and adjust year handling. Prefer `DATE_AND_TIME` intrinsic.

---

## T-17 — `NAMELIST` format differences

**Symptom:** namelist files from Solaris fail to read.

**Cause:** Sun and gfortran namelist I/O differ slightly in whitespace handling
and delimiter acceptance.

**Fix:** test with golden namelist files; adjust input files or use explicit
formatted I/O if incompatible.

---

## T-18 — `PAUSE` / `STOP` output text

**Symptom:** `STOP 'msg'` prints differently (Sun printed `msg` + newline;
gfortran prints `STOP msg`). Scripts parsing stdout break.

**Fix:** update parsing scripts, or replace `STOP 'msg'` with
`WRITE(*,*) 'msg'` + `STOP`.

---

## T-19 — Command-line argument intrinsics

**Symptom:** `IARGC`/`GETARG` behavior differences.

**Cause:** Sun `IARGC`/`GETARG` (libU77) vs gfortran GNU intrinsics — mostly
compatible, but `GETARG` index 0 (program name) handling may differ.

**Fix:** prefer `COMMAND_ARGUMENT_COUNT`/`GET_COMMAND_ARGUMENT` (F2003), or
verify `GETARG(0, ...)` behavior.

---

## T-20 — `flush` / unit handling / `INQUIRE`

**Symptom:** buffered output appears in wrong order; `INQUIRE` returns different
values for `EXIST`, `OPENED`, `RECL`.

**Cause:** runtime library differences.

**Fix:** add explicit `FLUSH` statements; test `INQUIRE` behavior against golden.
gfortran's `INQUIRE` is standard-conforming; Sun had quirks — adjust expectations.

---

## T-21 — `libsunmath` FP exception handling

**Symptom:** FP exceptions trapped or ignored differently; NaN propagation
differs.

**Cause:** Sun `ieee_handler`/`ieee_flags` vs gfortran `-ffpe-trap` /
`IEEE_ARITHMETIC`.

**Fix:** use `IEEE_ARITHMETIC` module (`IEEE_SET_HALTING_MODE`, `IEEE_GET_FLAG`)
or C `<fenv.h>`. Compile with `-ffpe-trap=invalid,zero,overflow` for debugging.

---

## T-22 — `alloca` / variable-length arrays in C

**Symptom:** stack overflow; crashes.

**Cause:** Sun `cc` `alloca` vs GCC `alloca`/VLA — behavior similar, but stack
sizes and red-zone usage differ.

**Fix:** prefer `malloc`/`free` for large allocations; check stack limits
(`ulimit -s`).

---

## T-23 — `-xprofile` / PGO artifacts

**Symptom:** build fails with missing profile files.

**Cause:** Sun PGO (`-xprofile=collect:dir`, `-xprofile=use:dir`) vs GCC PGO
(`-fprofile-generate`, `-fprofile-use`).

**Fix:** delete Sun profile dirs; regenerate with GCC flags if PGO is needed.

---

## T-24 — `f77` runtime library ordering / `main`

**Symptom:** link errors about `main`, `MAIN__`, or duplicate symbols.

**Cause:** Sun `f77` generated `MAIN__` for the Fortran main program; gfortran
also uses `MAIN__` but the link driver differs.

**Fix:** link with `gfortran` (not `gcc`) as the driver. If C `main()` calls
Fortran, link with `gfortran` or add `-lgfortran`. If both C and Fortran define
`main`/`PROGRAM`, resolve the conflict (only one entry point).

---

## T-25 — `EQUIVALENCE` + `COMMON` + `SAVE` interactions

**Symptom:** data corruption; variables alias unexpectedly.

**Cause:** Sun `f77`'s static allocation made `EQUIVALENCE`'d variables always
resident. gfortran with `-fno-automatic` matches, but without it, stack
allocation can break aliasing assumptions.

**Fix:** `-fno-automatic` (baseline). Audit `EQUIVALENCE` groups for correctness.