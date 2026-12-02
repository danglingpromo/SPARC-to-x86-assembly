# PLAN — rebuilding `SPARC-to-x86-assembly` as a working toolchain

**Goal:** given a SPARC `f77 -S` assembly file (reference, produced on the Solaris box) and
the *same-named* Fortran source, produce an x86-64 object/assembly for that one source file
that (a) is numerically equivalent to the SPARC reference for `+ - * / sqrt` to the bit,
and (b) reproduces SPARC math-library behaviour well inside 1e-6. The result must drop into
the existing large F77 program's build in place of the compiler-generated object for that
file.

**Hard constraints**

- The tool runs *only* on Linux x86-64. Nothing may require a SPARC machine, a SPARC
  emulator, or network access at run time.
- Pure Python 3 standard library. No third-party wheels (`pypcode`, `angr`, LLVM) in the
  first pass — they are offline-unfriendly and far heavier than the problem needs.
- No unit tests exist for the original program; the only oracle is a full-program test run
  with input files. So every tool must be **static** (works on `.s` text) plus optionally
  **local** (compile one file and run *it*, never the whole program).
- Never guess: unsupported instruction → hard error with the file/line.

**Design decision (important).** A full SPARC-p-code → x86 binary emitter is a research
project and is *not* what solves this problem. The deltas come from a handful of
well-understood semantic differences. Therefore the tool is a **source/assembly-level
normalizer**:

```
foo.f  --gfortran (mapped flags)-->  foo.x86.s  --normalize-->  foo.x86.f77port.s
                                          |                          |
                                   foo.sparc.s (reference)     gcc -c  --> foo.o  (drop-in)
                                          |
                                     compare --> delta report
```

A p-code lifting backend (`pypcode`) is kept as an **optional phase-3 escape hatch** for
single instructions the normalizer can prove it cannot reproduce; it is never on the
critical path and never a runtime dependency.

---

## The 16 steps

1. **Freeze the contract.** Document that `+ - * / sqrt` must be bit-identical and that
   transcendentials (`exp`, `log`, `sin`, `cos`, `pow`) may only be matched within 1e-6 by
   using kernel shims. Write `docs/FLOATING_POINT.md`.
2. **Flag translator** (`f77port/flags.py`). Map a Sun `f77` flag list (`-g -O -KPIC -DSYSV`,
   `-xtypemap`, `-r8`, `-dalign`, `-xvector`, …) onto the closest `gfortran` set, emitting the
   *audit* flag set by default: `-O1 -g -ffp-contract=off -fno-fast-math -fno-tree-vectorize
   -mfpmath=sse -march=x86-64 -std=legacy -fno-automatic -finit-local-zero
   -ffixed-line-length-none`. Warn on every construct that cannot be reproduced
   (`-fast`, `-xlibmil`, `-xtypemap=real:64`, `REAL*16`).
3. **Assembly parser** (`f77port/asmparse.py`). Dialect-tagged line reader: strip `!`/`#`
   comments, keep directives, split `label:` from mnemonic+operands, tolerate SPARC
   `%f0`/`%o1`/`[%o1+8]` and AT&T `%xmm0`/`8(%rsp)` syntax.
4. **Op-class table** (`f77port/opclass.py`). Map every mnemonic to a *semantic class*:
   `FP_MUL/ADD/SUB/DIV/SQRT/CMP/CVT`, `FMA`, `X87`, `PACKED` (VIS/pd/ps), `TRANSC_CALL`,
   `TRANSC_INLINE` (x87 `fsin`, `fsqrt`), `CALL`, `MOVE`, `INT`, `BRANCH`, `OTHER`.
   SPARC FP-branch mnemonics (`fba`, `fbne`, …) must classify as `BRANCH`, not `FP_*`.
5. **Histogram + leak detector** (`f77port/compare.py`). Whole-file and per-loop-body
   counts. Hard failures: any `FMA`, `X87`, `PACKED`, `TRANSC_INLINE` on the x86 side
   (the SPARC reference can have none of them under `-O` with no `-fast`).
6. **Loop-body extraction** (`f77port/compare.py`). Find backward branches, take
   `[target, branch]` as a body, pick the dominant body by FP-op count. This is what makes
   the comparison unroll-proof.
7. **Ratio comparison** (`f77port/compare.py`). Compare class *shares* (unroll-invariant)
   with a documented tolerance, and a hard "class present on one side only" check. Report
   the inferred unroll factor so absolute counts can still be sanity-checked.
8. **FMA expansion** (`f77port/normalize.py`). Rewrite `vfmadd132/213/231{s,d}` into
   `mulsd`+`addsd` in the correct AT&T operand order, using a scratch `%xmm15`. `vfnmadd` /
   FMA4 → explicit unsupported error (never a guess).
9. **FTZ/DAZ guard** (`f77port/normalize.py`). Inject `stmxcsr` / mask / `ldmxcsr` into the
   function prologue and restore before `leave`/`ret`, growing the frame by 16 bytes so
   alignment and stack arguments are untouched. Handles frame-pointer and leaf variants.
10. **libm shim redirection** (`f77port/normalize.py`). Rewrite `call exp@PLT` →
    `call __f77port_exp` etc.; emit `shims/sun_libm_shim.c` (default: pass-through to glibc,
    later: Sun-matching kernels) and `shims/Makefile`.
11. **Verification gate** (`f77port/normalize.py`). After rewriting, re-parse the output and
    assert: zero FMA/X87/PACKED remain, balance of `subq/addq`, every `ret` preceded by a
    restore. Refuse to write output if the gate fails.
12. **CLI** (`f77port/cli.py`). `flags`, `compare`, `normalize`, `pair` (compile `foo.f` →
    `foo.x86.s` with the mapped flags in a temp dir, compare against `foo.sparc.s`,
    normalize, print a concise report). `pair` is the day-to-day entry point.
13. **Synthetic fixtures** (`tests/fixtures/`). A hand-written SPARC `.s` and the matching
    x86 `.s` for one SAXPY-style loop, plus a `sample.f`, plus deliberately broken variants
    (FMA leak, x87 leak, packed leak, mismatched ratio).
14. **Unit tests** (`tests/test_*.py`, stdlib `unittest`). flags mapping, mnemonic
    classification (incl. FP-branch traps), histogram/ratio/leak logic, loop extraction,
    FMA expansion correctness, guard insertion for both prologue shapes, gate refusals.
15. **Docs** (`docs/ASM_WORKFLOW.md`). Exactly what to hand the tool, what it writes, how to
    splice the object into the existing Makefile, and the interpretation table (ratios match
    ⇒ rounding; ratios differ ⇒ different computation ⇒ inspect source).
16. **Validate end-to-end on x86 only.** `gcc -c` the normalized `.s`, link the shim, and
    confirm the object exposes the same symbol as the compiler-generated one (`nm`), with
    zero undefined symbols except libc/libm. Commit, tag `v0.1.0`.

---

## What "success" looks like

| Symptom in the full test | Meaning | Action |
|---|---|---|
| Deltas vanish after using `-ffp-contract=off` | FMA contraction | keep audit flags; raise tolerance only for libm |
| Deltas > 1e-6 persist on `+ - * /` only | a real bug (uninit, aliasing, endian read) | `-fcheck=all`, valgrind |
| Ratios differ for a file | that file computes something else | inspect `#ifdef SYSV`, Sun extensions |
| Deltas only in transcendental-heavy code | libm kernel | shim or tolerance |
| Rest identical at 1e-13 | port is done | ship |

## Explicit non-goals (phase 3+)

- Full SPARC p-code → x86 emitter (`pypcode` optional backend).
- SPARC emulation / QEMU for oracle generation.
- SoftFloat reference build (only if a specific op proves unreproducible).