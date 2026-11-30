# CHECKLISTS: phase-by-phase acceptance criteria

Print these. Check items off. Do not proceed to the next phase until every item
in the current phase passes.

---

## Phase 0 — Inventory

- [ ] `file-inventory.txt` created (all `.f`, `.c`, `.h`, `.s`, `.il`, `Makefile*`).
- [ ] `extension-suspects.txt` created (files with Sun extensions).
- [ ] `sunlib-suspects.txt` created (files referencing `libU77`/`libF77`/`libsunmath`/etc.).
- [ ] `io-suspects.txt` created (files with `ENCODE`/`DECODE`/`Q` descriptors).
- [ ] Machine-readable inventory table (CSV/JSON) with per-file dialect + extensions + I/O style.
- [ ] Solaris build captured: `golden/` with stdout, stderr, exit codes, output files.
- [ ] `md5` of every golden binary output recorded.
- [ ] Characterization tests written (if no test suite existed).

## Phase 1 — Toolchain and build skeleton

- [ ] `gfortran --version` ≥ 8.5 on RHEL 8 target.
- [ ] `gcc --version` on target.
- [ ] Baseline `FFLAGS`/`CFLAGS` set in Makefile (see `FLAG_MAPPING.md` §5).
- [ ] All Sun-only flags removed from Makefiles (see `FLAG_MAPPING.md` §6).
- [ ] `f77` → `$(FC)`, `cc` → `$(CC)` substitutions done.
- [ ] `libF77`/`libU77`/`libsunmath`/`libsunimath`/`libsunperf` references removed or mapped.
- [ ] `-lsocket -lnsl` dropped (or confirmed needed).
- [ ] `make` runs to completion producing object files (link errors OK; compile errors NOT OK).

## Phase 2 — Mechanical source transformation

- [ ] All `ENCODE`/`DECODE` → internal `READ`/`WRITE` (T-04).
- [ ] All `STRUCTURE`/`RECORD` → `TYPE`/`TYPE()` (T-05); `.` field access → `%`.
- [ ] All `Q` descriptors replaced (T-06).
- [ ] `LOC()` → `C_LOC` or confirmed GNU `LOC` works.
- [ ] `%VAL`/`%REF`/`%LOC` in `CALL` → confirmed GNU extensions or `ISO_C_BINDING`.
- [ ] `DFLOAT`/`DREAL` → `DBLE` (or confirmed `-std=legacy` accepts).
- [ ] Hollerith constants confirmed working with `-std=legacy`.
- [ ] `ASSIGN`/`ASSIGNED GOTO` confirmed working with `-std=legacy`.
- [ ] `PAUSE` statements identified (replace later).
- [ ] Every `.f` compiles to object with zero errors.
- [ ] Every `.c` compiles to object with zero errors.
- [ ] All diagnostics classified (syntax / type / extension / warning) and logged.

## Phase 3 — Library porting

- [ ] `libU77` usage enumerated; each call mapped to gfortran intrinsic or shim (T-09).
- [ ] `libF77` dependency deleted (in `libgfortran`).
- [ ] `libsunmath`/`libsunimath` usage enumerated; each mapped (T-11).
- [ ] `libsunperf` → OpenBLAS/LAPACK (if used).
- [ ] `nm -u` on all objects: every undefined symbol classified and resolved.
- [ ] `libu77_shim` written (if needed) and compiles.

## Phase 4 — Link and first run

- [ ] Link line uses `gfortran` as driver (or `-lgfortran` added).
- [ ] Program links with zero undefined symbols.
- [ ] Program starts and runs the smallest golden test (output may differ).
- [ ] First-run failures classified (endianness / uninit / `REAL*16` / record markers).

## Phase 5 — Architecture-specific code

- [ ] All SPARC asm / `.il` / `asm()` rewritten or deleted (T-10).
- [ ] Endianness audit complete; decision documented per binary file (T-01).
- [ ] Unformatted record markers verified (4-byte vs 8-byte) (T-03).
- [ ] `REAL*16`/`long double` audit complete; decision documented per site (T-07).
- [ ] Struct layout verified (`sizeof`/`offsetof`) for any cross-boundary structs.
- [ ] `char` signedness audited (T-15).
- [ ] `IDATE`/time routines audited (T-16).

## Phase 6 — Numerical validation and hardening

- [ ] Full golden suite run; every test classified (byte-identical / FP-tolerance / bug).
- [ ] FP tolerances documented (relative error bounds per data type).
- [ ] `-ffp-contract=off` considered if SPARC results were non-fused.
- [ ] Debug build (`-fcheck=all -ffpe-trap=...`) runs clean on full suite.
- [ ] ASan/UBSan build runs clean on full suite (C code).
- [ ] Valgrind run clean (or findings documented and fixed).
- [ ] All `COMMON` block declarations audited for consistency (T-12).
- [ ] All `EQUIVALENCE` overlays audited (T-13).
- [ ] Every Fortran↔C boundary verified against `ABI_AND_LINKAGE.md` §6 checklist.
- [ ] `-O2` build produces same results as `-O0` (within tolerance).
- [ ] Full golden suite passes within documented tolerances at `-O2`.

## Phase 7 — Cleanup (optional)

- [ ] `-std=legacy` tightened to `-std=f77`/`f95` file-by-file where possible.
- [ ] `-fno-range-check` removed where not needed.
- [ ] `-fno-automatic` removed where code doesn't rely on static locals.
- [ ] `-Wall -Wextra` clean.
- [ ] `PORTING_NOTES.md` written (all decisions, especially T-01/T-07).

---

## Cross-cutting (verify continuously)

- [ ] `PORTING_NOTES.md` updated after every decision.
- [ ] Golden suite run after every phase; regression halts the port.
- [ ] Diffs kept minimal and mechanical (no opportunistic refactoring).
- [ ] One transformation class at a time; compile after each.
- [ ] Every behavioral change has a test.

---

## Final acceptance

- [ ] All phases complete.
- [ ] Full golden suite passes on RHEL 8 x86_64 within documented tolerances.
- [ ] Debug build clean under `-fcheck=all`, ASan, UBSan, valgrind.
- [ ] Production build (`-O2 -march=native`) verified numerically.
- [ ] `PORTING_NOTES.md` complete and reviewed.
- [ ] Build instructions documented (how to build on RHEL 8 from clean checkout).
- [ ] Binary file format compatibility documented (which files converted, which regenerated).