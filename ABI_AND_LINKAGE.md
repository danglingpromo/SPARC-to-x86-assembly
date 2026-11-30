# ABI AND LINKAGE: SPARC v9 / Solaris → x86_64 / Linux (RHEL 8)

Reference for mixed Fortran + C code. Verify every cross-language boundary against
this document during Phase 6 of the port.

---

## 1. Name mangling (Fortran ↔ C)

| Entity | Sun `f77` | gfortran | Compatible? |
|---|---|---|---|
| Subroutine `FOO` | `foo_` | `foo_` | ✅ identical |
| Function `FOO` | `foo_` | `foo_` | ✅ |
| `BLOCK DATA` | `foo_` | `foo_` | ✅ |
| Common block `BLK` | `blk_` | `blk_` | ✅ |
| Common block `BLANK` (unnamed) | `BLANK__` / `__BLANK__` (Sun: `BLANK__`) | `__BLANK__` | ⚠️ verify |
| Module procedure | N/A (F77) | `__modname_MOD_proc` | N/A |
| Case | lowercase | lowercase | ✅ |
| Trailing underscore count | exactly one | exactly one | ✅ |
| Name length limit | **6 chars significant** in strict F77 (Sun relaxed this) | unlimited | ✅ (gfortran never truncates) |

**Practical rule:** for F77 code, Sun `f77` and gfortran mangling are identical
(`lowercase + _`). C code that calls Fortran with `extern void foo_();` works
unchanged. The unnamed common block symbol name is the one place to verify with
`nm` on both platforms.

### 1.1 Verifying with `nm`

```sh
# On Solaris:
nm prog.o | grep -i 'common\|foo'
# On Linux:
nm prog.o | grep -i 'common\|foo'
```

Compare symbol spellings for: every cross-language call, every common block,
every function pointer stored in a variable.

---

## 2. Calling conventions

### 2.1 Argument passing

- **Fortran passes everything by reference** (address of the variable/expression).
  Sun `f77` and gfortran both. C callers must pass pointers.
- **Return values:**
  - `INTEGER`, `REAL`, `LOGICAL`, `DOUBLE PRECISION` → returned in register
    (`%rax`/`%eax` on x86_64; `%o0` on SPARC). C `extern int foo_();` works.
  - `COMPLEX` → SPARC: returned in memory via hidden pointer (Sun `f77` used
    `%o0` for the address); x86_64 SysV: `float _Complex` in `%xmm0`, `double _Complex`
    in `%xmm0/%xmm1`. **Mixed-language complex returns need verification** — safest
    is to return via a subroutine with an `intent(out)` argument.
  - `CHARACTER*` function → returned via hidden first argument (pointer to a
    caller-allocated buffer) + hidden length argument at the end. Both Sun and
    gfortran do this, but the hidden arg position must be verified per call.

### 2.2 Hidden arguments (character length)

For any procedure with `CHARACTER` dummy arguments, both compilers append the
length of each character argument **after all visible arguments**, in order.
Example:

```fortran
SUBROUTINE S(A, B, C)
  CHARACTER*(*) A, B
  INTEGER C
```

compiles to (conceptual): `s_(a, b, c, len_a, len_b)` where `len_a`, `len_b` are
`INTEGER` (4 bytes in Sun `f77` default; **gfortran uses `size_t` = 8 bytes on
x86_64** — trap T-08!).

**Trap T-08 (hidden length type):** Sun `f77` passed hidden lengths as `INTEGER`
(4 bytes). gfortran passes them as `size_t` (8 bytes on x86_64). If C code
implements a Fortran-callable routine with `CHARACTER` args and declares the
hidden lengths as `int`, it will read garbage on gfortran. Fix: declare hidden
lengths as `size_t` (or `long`) in the C prototype.

### 2.3 Register/stack differences (only matters for hand-written asm)

| | SPARC v9 | x86_64 SysV |
|---|---|---|
| Integer args | `%o0-%o5`, then stack (16-byte slots) | `%rdi, %rsi, %rdx, %rcx, %r8, %r9`, then stack (8-byte slots) |
| FP args | `%d0-%d15` (paired) | `%xmm0-%xmm7` |
| Return int | `%o0` | `%rax` |
| Return FP | `%d0` | `%xmm0` |
| Stack alignment | 16-byte | 16-byte |
| Register windows | yes (`save`/`restore`) | no |

Hand-written asm must be rewritten (guide Phase 5). Pure C/Fortran code is
unaffected.

---

## 3. Data layout

### 3.1 Type sizes (LP64 both platforms)

| Type | SPARC v9 Solaris | x86_64 Linux | Notes |
|---|---|---|---|
| `char` | 1 | 1 | |
| `short` | 2 | 2 | |
| `int` | 4 | 4 | |
| `long` | 8 | 8 | ✅ same (LP64) |
| `long long` | 8 | 8 | |
| `float` | 4 | 4 | |
| `double` | 8 | 8 | |
| `long double` | **16** (binary128) | **10** (80-bit x87, padded to 16) | ⚠️ trap T-07 |
| pointer | 8 | 8 | |
| `size_t` | 8 | 8 | |
| `time_t` | 8 (Solaris 10+) | 8 (RHEL 8) | |
| `off_t` | 8 (with `-D_FILE_OFFSET_BITS=64`) | 8 (RHEL 8 default) | |

### 3.2 Fortran type sizes

| Fortran | Sun `f77` | gfortran | Notes |
|---|---|---|---|
| `INTEGER` | 4 | 4 | unless `-i8`/`-fdefault-integer-8` |
| `INTEGER*8` | 8 | 8 | |
| `REAL` | 4 | 4 | |
| `DOUBLE PRECISION` | 8 | 8 | |
| `REAL*8` | 8 | 8 | |
| `REAL*16` | **16** (binary128) | **10** (x87 ext, padded to 16) | ⚠️ trap T-07 |
| `COMPLEX` | 8 (2×4) | 8 | |
| `DOUBLE COMPLEX` | 16 (2×8) | 16 | |
| `LOGICAL` | 4 | 4 | |
| `LOGICAL*1` | 1 | 1 | |
| `BYTE` | 1 | 1 | |
| `CHARACTER*n` | n bytes | n bytes | |

### 3.3 Struct padding / alignment

- SPARC v9 ABI: 8-byte alignment for `double`/`long double`/pointers; structs
  padded to max member alignment.
- SysV AMD64 ABI: same rules for standard types, **but `long double` (80-bit)
  has 16-byte alignment and 16-byte size on x86_64**, while SPARC `long double`
  (binary128) is 16 bytes with 16-byte alignment. Sizes match but **bit patterns
  do not**.
- Bitfield layout: implementation-defined; GCC and Sun CC may order bitfields
  differently. If structs with bitfields cross a file or language boundary,
  verify with `offsetof`/`sizeof` prints on both platforms.

### 3.4 `COMMON` blocks and `EQUIVALENCE`

- `COMMON` block layout is compiler-independent given identical declarations —
  but **verify every file that declares the same `COMMON` uses identical types
  and order**. Sun `f77` was lax; gfortran with `-fcheck` won't catch mismatches
  either — audit manually.
- `EQUIVALENCE` overlays: byte layout is the same, but endianness changes the
  meaning of byte-level overlays (trap T-01).
- Unnamed `COMMON` symbol name differs between compilers (see §1) — verify with
  `nm` if C code references it.

---

## 4. Interop patterns

### 4.1 C calling Fortran

```c
/* foo.f: SUBROUTINE FOO(A, B) ; INTEGER A ; REAL B */
extern void foo_(int *a, float *b);   /* pass by reference */

int main(void) {
    int a = 42; float b = 1.5f;
    foo_(&a, &b);
    return 0;
}
```

Link with `gfortran` (or `gcc ... -lgfortran`).

### 4.2 Fortran calling C

```c
/* bar.c */
void bar_(int *n, double *x) { *x = *n * 2.0; }
```

```fortran
      PROGRAM MAIN
      INTEGER N
      DOUBLE PRECISION X
      N = 21
      CALL BAR(N, X)
      PRINT *, X
      END
```

### 4.3 Character arguments across the boundary

```c
/* Fortran: CALL SHOW(MSG) with CHARACTER*(*) MSG */
extern void show_(char *msg, size_t msg_len);  /* gfortran: size_t length LAST */
/* Sun f77 would have been: extern void show_(char *msg, int msg_len); */
```

**Trap T-08 applies here.** If the C side is shared with the old Solaris build,
use `#ifdef __linux__` / `#ifdef __sun` to switch the length type, or always use
`size_t` and rebuild both sides.

### 4.4 Function pointers

Fortran `EXTERNAL` passed to C: the C side receives the address of the Fortran
subroutine. Declare as `void (*)(void)` or a matching prototype. Works identically
on both platforms.

### 4.5 `ISO_C_BINDING` (recommended for new interop code)

```fortran
USE ISO_C_BINDING
INTERFACE
  SUBROUTINE c_fun(x) BIND(C, NAME="c_fun")
    IMPORT :: C_DOUBLE
    REAL(C_DOUBLE) :: x
  END SUBROUTINE
END INTERFACE
```

`BIND(C)` gives explicit, portable mangling (no underscore) and C types. Use for
any new interop code; leave legacy `foo_` boundaries alone unless they break.

---

## 5. System V AMD64 ABI quick notes (for asm porting)

- Args: `%rdi, %rsi, %rdx, %rcx, %r8, %r9` (int/ptr), `%xmm0-%xmm7` (FP).
- Return: `%rax` (int), `%xmm0` (FP), `%rax/%rdx` (128-bit int).
- Callee-saved: `%rbx, %rbp, %r12-%r15`.
- Caller-saved: everything else.
- Red zone: 128 bytes below `%rsp` (leaf functions may use without adjusting).
- Stack must be 16-byte aligned at `call` instruction.
- Varargs: `%al` holds count of vector registers used.

---

## 6. Verification checklist per boundary

For each Fortran↔C call site:

- [ ] Symbol name matches (`nm` on both platforms).
- [ ] All args passed by reference (Fortran semantics) — C side uses pointers.
- [ ] Integer widths match (`INTEGER` ↔ `int`, `INTEGER*8` ↔ `long`/`long long`).
- [ ] Real widths match (`REAL` ↔ `float`, `DOUBLE PRECISION` ↔ `double`).
- [ ] `REAL*16`/`long double` decision documented (trap T-07).
- [ ] Hidden character lengths declared as `size_t` on the C side (trap T-08).
- [ ] Return value handling matches (especially `COMPLEX` and `CHARACTER`).
- [ ] `COMMON` block declarations identical in every referencing file.
- [ ] Struct layouts verified with `sizeof`/`offsetof` prints if crossing a boundary.
- [ ] Endianness of any byte-level overlay audited (trap T-01).