# Manual

The tool proves the *arithmetic*. This is the rest of the port.

`f77port analyze` guarantees bit-identical `+ - * / SQRT` between a SPARC
reference listing and an x86 build, and reports when it cannot. Everything else —
endianness, Sun language extensions, `libsunmath`, the Fortran/C boundary — is
source work no tool can do for you. That is what follows.

Command reference, exit codes and build splicing: [`ASM_WORKFLOW.md`](ASM_WORKFLOW.md).
Why the transformations exist: [`FLOATING_POINT.md`](FLOATING_POINT.md).

---

## 1. Getting a reference listing

The SPARC `.s` must come from the Solaris 9 box, built with the same `f77` that
produced the shipped binaries. Sun's `-S` writes `foo.s` next to `foo.f`, so move
it:

```sh
f77 -g -O -KPIC -DSYSV -c foo.f -o foo.o && objdump -d foo.o > foo.sparc.s
```

**Copy the production flags exactly — this is the one thing the tool cannot
verify for you.** With no `-xarch`, Solaris 9 `f77` emits **32-bit** SPARC even on
UltraSPARC v9 hardware, so an UltraSPARC box does not imply 64-bit code.
`-xarch=v9` is what selects 64-bit instead. The word size changes every
instruction and most of the ABI, and the tool has no way to detect a mismatch from
the listing text alone.

`f77port init` derives `sparc_mode` from `-xarch` when it is present, and records
`v8plus` (32-bit) when it is absent. That matches the usual Solaris 9 build. If
your Makefile does pass `-xarch=something`, pass the same thing here.

`v8plus` is 32-bit user code on a v9 kernel: pointers are 32-bit even though the
hardware is 64-bit.

Use the production build's flags. `-O` and `-O2` select different instructions but
the same arithmetic. `-fast` does not, and `f77port flags` says so:

> `-fast implies non-IEEE (reassociation, fast-math); SPARC reference did NOT use
> it -> we do not emit -ffast-math`

## 2. When the report says FAIL

| Message | Meaning |
|---|---|
| `variance op present on x86: <class>` | gfortran flags are wrong — use the audit set (§5) |
| `FP classes only on SPARC side` | the source you compiled is not the source behind the listing |
| `FP classes only on x86 side` | same, in reverse — check `#ifdef SYSV` and inlined helpers |
| `class <name> share differs by <n>` | the operation mixes differ — check the source, and check the loop body extent (below) |
| `no loop body found in the ... listing` | a note, not a failure: the loop was inlined; whole-file counts still apply |

**The comparison counts operations; it does not execute code.** A `PASS` means the
`+ - * / SQRT` operations are the same *kind* and in the same *proportion* — which
is the strongest statement available from static text, and the reason `normalize`
then rewrites the assembly to force the same rounding. It is not a claim that the
two builds return the same numbers. Only running both would establish that.

When a comparison fails only in the loop-body section while the whole-file check
passes, suspect the body *extent* before suspecting the source. SPARC's branch
delay slot is one instruction past the branch and the tool counts it; a compiler
that schedules work differently across that boundary can make two equivalent loops
look unlike.

A `PASS` with a drifting downstream result means the delta is outside the FPU, not a
rounding problem. Go to §9.

## 3. Sun language extensions

| Sun `f77` | gfortran |
|---|---|
| `STRUCTURE /n/ … END STRUCTURE`, `RECORD /n/ v` | F90 `TYPE`; `.field` → `%field` |
| `ENCODE(n,f,b) list` | `WRITE(b,f) list` — internal file, `b` is `CHARACTER` |
| `DECODE(n,f,b) list` | `READ(b,f) list` |
| `Q` edit descriptor | `ES25.16E3`, or `Z`/`O`/`B` for hex/octal/binary |
| `LOC(x)` | `C_LOC` (`ISO_C_BINDING`), or GNU `LOC`/`%LOC` |
| `%VAL`/`%REF` in `CALL` | `ISO_C_BINDING` interfaces, or GNU `%VAL`/`%REF` |
| `AUTOMATIC` / `STATIC` | `-fno-automatic` for the whole build |
| `REAL*16` | **not binary128** — see §7.3 |
| Hollerith `4HABCD` | works with `-std=legacy` |
| `ASSIGN` / assigned `GOTO` | works with `-std=legacy` |
| `PAUSE` | works; replace with `STOP` in batch code |
| `IDATE`, `ITIME` | gfortran reorders the arguments — check every call site |
| `DFLOAT`, `DREAL`, `SNGL` | accepted with `-std=legacy` |

Fixed form: `.f`/`.for`/`.f77` are auto-detected, column 6 accepts any non-blank,
long lines need `-ffixed-line-length-none`.

## 4. Libraries

Solaris 9 `f77` is Sun WorkShop/Forte, which links some of these by default rather
than on request — so they appear in link lines that nobody wrote.

| Sun | Replacement |
|---|---|
| `libF77` | nothing — `libgfortran` provides the helpers |
| `libU77` | gfortran GNU intrinsics cover most: `GETENV`, `SYSTEM`, `TIME`, `ETIME`, `IDATE`, `HOSTNM`, `GETLOG`, `GETCWD`, `GETPID`, `FSEEK`, `FTELL`, `FLUSH`, `SIGNAL`, `ALARM`, `SLEEP`, `KILL`, `LINK`, `UNLINK`, `RENAME`, `STAT`, `IERRNO`, `ABORT`, `IRAND`, `RAND`. Port only what the source actually calls |
| `libsunmath` | C99 `<math.h>`/`<fenv.h>`; quad `_Q_*` → `libquadmath` (§7.3) |
| `libsunimath` | native on x86-64 — delete the calls |
| `libfsu`, `libfui`, `libmopt` | nothing — Sun Studio Fortran I/O and math optimiser. `libgfortran` provides the I/O; the optimiser has no role once the audit flags are on |
| `libsunperf` / `-xlic_lib=sunperf` | `-lopenblas -llapack`; symbol mangling is identical |
| `-lsocket -lnsl` | drop — in glibc |
| `-ldl` | keep on RHEL 8 (glibc 2.28 predates the libc merge) |

Link with `gfortran` as the driver so `libgfortran` is pulled in, even when `main`
is C.

## 5. Flags

`f77port flags --sun="-g -O -KPIC -DSYSV"` produces the audit set. It is the only
set under which the tool's guarantee is reachable:

```make
FFLAGS = -O1 -g -ffp-contract=off -fno-fast-math -fno-tree-vectorize \
         -mfpmath=sse -march=x86-64 -std=legacy -fno-automatic \
         -finit-local-zero -ffixed-line-length-none -frecord-marker=4 \
         -fno-omit-frame-pointer
```

Each flag removes one cause of divergence:

| Flag | Removes |
|---|---|
| `-ffp-contract=off` | FMA contraction — SPARC has no fused multiply-add |
| `-mfpmath=sse` | 80-bit x87 intermediates |
| `-fno-tree-vectorize`, `-march=x86-64` | vector reassociation and packed math, so builds stay reproducible |
| `-fno-automatic -finit-local-zero` | Sun's static, zero-filled locals |
| `-fno-fast-math` | FTZ/DAZ and reassociation |
| `-frecord-marker=4` | Sun's 4-byte unformatted record markers |
| `-fno-omit-frame-pointer` | see below — it is about the MXCSR guard, not the arithmetic |

`-fno-omit-frame-pointer` is not a numerics flag. The MXCSR save/restore slots
are addressed from `%rbp` because the compiler moves `%rsp` freely while
allocating locals. A guard that reserves its slots with `subq $16, %rsp` shifts
every `%rsp`-relative offset in the function — stack-passed arguments, spills,
outgoing call slots — and silently returns wrong answers. Keeping a frame pointer
costs one register and a `push`; the floating-point instruction mix is
unchanged.

Functions that gcc still emits without a frame pointer (true leaves with no
locals) get a **red-zone** guard instead: `-8(%rsp)`/`-4(%rsp)`, the 128 bytes
the x86-64 ABI guarantees are safe for exactly this purpose. `%rsp` is never
touched, so no offset can shift. If the compiler has already used the red zone,
the tool declines to insert a guard and says so rather than overwriting it.

`-O1` matches the SPARC `-O` level without enabling vectorisation. Raise it only
after the arithmetic matches.

`-O1` is the right default for *verifying* the port, but it is the wrong level
for *inspecting* it. Two things vanish under optimisation that you may need to
see:

* **Side-effect-free code is deleted.** A subroutine whose only writes are to
  locals it never returns, or a dead branch that cannot be taken, can compile
  to a bare `ret`. Compare a 300-instruction SPARC listing against a two-line
  x86 listing and the ratio check has nothing left to work with.
* **Instruction counts stop matching the source.** `-O` folds constant
  comparisons, shares common subexpressions and hoists loop-invariant work, so
  the number of `add`/`mul` operations no longer corresponds one-to-one with the
  Fortran statements. That is normal and not a porting defect.

When a routine looks suspiciously small, or you want to explain a numeric
difference by reading the code, rebuild both sides at `-O0`:

```
gfortran ... -O0 -S name.x86.f -o name.x86.s
f77      ... -O  -S name.sparc.f -o name.sparc.s   # Sun has no -O0 equivalent
```

The mismatch is unavoidable and deliberate: Sun's `f77` offers `-O` as its
lowest optimisation level, so the SPARC reference is always at least `-O`. What
matters is that the *set of arithmetic operations* agrees, not their count; the
tool compares class ratios for exactly that reason.

`-KPIC` is numerically irrelevant; it maps to `-fPIC`.

`-r8` and `-i8` are warned about rather than translated, because
`-fdefault-real-8` changes the meaning of every untyped `REAL` in the program.
Apply deliberately or not at all.

## 6. Architecture

**Endianness.** Solaris wrote big-endian binaries. Find the boundaries:

```sh
grep -rn 'EQUIVALENCE\|BYTE\|CHARACTER\*1\|union\|memcpy\|read(\|write(\|fread\|fwrite' \
     --include='*.f*' --include='*.c' --include='*.h' .
```

For each hit decide **convert-once**, **swap-on-read**, or **regenerate**, and
record the decision. `htonl`/`ntohl` call sites are already portable. C byte swaps:
`__builtin_bswap32`/`__builtin_bswap64`.

**Record markers.** Sun and gfortran both default to 4 bytes; the audit set pins it.
Confirm with a hexdump: the first 4 bytes should be the record length as a 4-byte
integer.

**`char` signedness.** Sun `char` was unsigned. If code relies on `char` holding
values above 127, compile the C with `-funsigned-char`.

**Alignment.** SPARC needed 8-byte alignment for doubles; x86 tolerates unaligned.
Struct padding can still differ where `long double` or bitfields appear. If a struct
is written to disk or shared with `COMMON`, print `sizeof` and `offsetof` on both
platforms and diff.

**SPARC assembly.** `.s`, `.il` and `asm()` blocks have no x86 equivalent. Rewrite
in portable C. Register-window and `ta` instruction uses are deleted outright.

## 7. Floating point

### 7.1 The contract

`+ - * / SQRT` is driven to bit-identical, and measured to be. `EXP`, `LOG`,
`SIN`, `COS`, `TAN`, `ASIN`, `ACOS`, `ATAN`, `ATAN2`, `SINH`, `COSH`, `TANH`,
`POW`, `ERF`, `LGAMMA` may differ in the last ulp: SPARC and glibc use different
kernels, and rewriting library code is out of scope. Measured drift, as raw hex
bit patterns over 1600 arguments, was **1 ulp at 0.1%** of them.

### 7.2 When a transcendental drifts

1. Accept it with a tolerance — correct whenever the surrounding arithmetic matches.
2. Route calls through `f77port normalize --shims`. `shims/sun_libm_shim.c`
   forwards each call to glibc; edit that file in place to substitute a different
   kernel. Nothing else changes.
3. Port the Sun kernel for that one call site, if a test proves it matters.

### 7.3 `REAL*16` / `long double`

SPARC `long double` is binary128. x86-64 `long double` is 80-bit x87. gfortran has
no binary128 kind — `SELECTED_REAL_KIND(33, 4931)` fails on x86.

Per site:

- needs the range or precision → `__float128` through C shims (`libquadmath`,
  `sinq`, `expq`, `quadmath_snprintf`)
- needs double → `REAL*8`
- storage only → keep the width, handle endianness on I/O

Audit every hit of `REAL*16`, `REAL(KIND=16)`, `long double`, `_Q_`,
`__float128`. Do not set `-fdefault-real-16`.

### 7.4 Denormals

Normalized assembly sets MXCSR to round-to-nearest with FTZ (bit 15) and DAZ
(bit 6) cleared, and restores the caller's value before every `ret`. Compile the
`.f` directly and denormals flush to zero, diverging silently. Check the
`normalize` notes: a function that makes calls but has no frame pointer is
**skipped**, and needs `-fno-omit-frame-pointer`.

## 8. The Fortran/C boundary

Name mangling is identical: `foo` → `foo_`, lowercase, one underscore, in both
compilers. Unnamed common blocks differ — verify with `nm` on both platforms.

Fortran passes everything by reference; C must take pointers. `INTEGER`, `REAL`,
`LOGICAL`, `DOUBLE PRECISION` return in a register (`%eax`/`%xmm0`). `COMPLEX`
returns differ between the two ABIs — return via an `intent(out)` argument.

**Hidden character lengths.** Both compilers append a length argument per
`CHARACTER` dummy, after all visible arguments. Sun passed them as `INTEGER` (4
bytes); gfortran passes `size_t` (8 bytes). A C routine called from Fortran that
declares those lengths as `int` reads garbage. Declare `size_t`.

Verify a boundary:

```sh
nm -u *.o | sort -u      # every undefined symbol needs an owner
```

## 9. Unexplained delta

| Symptom | Cause | Check |
|---|---|---|
| differs only in uninitialized-looking values, varies between runs | locals that were static under Sun | `-fno-automatic -finit-local-zero`, then add explicit `SAVE` |
| binary input/output garbled | endianness | §6 |
| fails to open unformatted files | record markers | hexdump the golden file |
| values above 127 turn negative | `char` signedness | `-funsigned-char` |
| `COMMON` values wrong across units | declaration mismatch | make all copies identical in order, type, size |
| `EQUIVALENCE` overlays wrong | byte order | replace with `TRANSFER` |
| results change between `-O0` and `-O2` | strict aliasing in C, or uninitialized memory | `-fno-strict-aliasing`, valgrind |
| works small, breaks large | denormals flushing | §7.4 |
| `REAL*16` overflows at 1e308 | 80-bit vs binary128 | §7.3 |

Debug builds:

```make
FFLAGS_DEBUG = -std=legacy -fno-automatic -finit-local-zero -g -O0 \
               -fcheck=all -fbacktrace -ffpe-trap=invalid,zero,overflow -Wall
CFLAGS_DEBUG = -g -O0 -fsanitize=address,undefined -fno-omit-frame-pointer
```