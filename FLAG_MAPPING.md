# FLAG MAPPING: Sun WorkShop `f77`/`cc` → `gfortran`/`gcc` (RHEL 8)

Mechanical translation tables. Apply these to Makefiles and build scripts.

---

## 1. Fortran compiler flags (`f77` → `gfortran`)

### 1.1 Optimization

| Sun `f77` | gfortran | Notes |
|---|---|---|
| `-O`, `-O1`, `-O2`, `-O3`, `-O4`, `-O5` | `-O`, `-O1`, `-O2`, `-O3` | Sun `-O4`/`-O5` = `-O3` + IPO → `-O3 -flto` |
| `-fast` | `-O3 -march=native -mtune=native -ffast-math` (approx) | Sun `-fast` implies non-IEEE; **do not use `-ffast-math` unless numerics allow** — safer: `-O3 -march=native` |
| `-xO1..5` | `-O1..-O3` | |
| `-xvector` | `-ftree-vectorize` (on by default at `-O3`) | |
| `-xipo` | `-flto` | |
| `-xinline=…` | `-finline-functions` / `__attribute__((always_inline))` | |
| `-xtarget=native` / `-xtarget=ultra` | `-march=native` / `-march=native` | SPARC targets have no x86 equivalent; always use `native` or explicit `-march=` |
| `-xarch=v9` / `-xarch=sparcvis` | *(drop)* | x86-64 is the baseline |
| `-xregs=no%appl` / `-xregs=no%float` | *(drop)* | SPARC register-window conventions |
| `-xlibmieee` | *(drop)* | gfortran is IEEE by default |
| `-xlibmil` | *(drop)* or `-ffast-math` (only if safe) | |
| `-fnonstd` | `-ffpe-trap=invalid,zero,overflow` | non-IEEE trap mode |
| `-fns` | *(drop)* or `-ffast-math` | non-standard FP |

### 1.2 Language / dialect

| Sun `f77` | gfortran | Notes |
|---|---|---|
| *(default F77 mode)* | `-std=legacy` | Accepts F77 + extensions; recommended baseline |
| `-e` (accept extra chars) | `-ffixed-line-length-none` | |
| `-f` / `-fixed` | *(default for `.f`)* | |
| `-free` / `-freeform` | `-ffree-form` | |
| `-u` (implicit none) | `-fimplicit-none` | |
| `-pic` | `-fPIC` | |
| `-PIC` | `-fPIC` | |
| `-misalign` | *(drop)* | x86 tolerates unaligned |
| `-dalign` | *(drop)* / `-falign-commons` (rarely needed) | |
| `-r8` / `-xtypemap=real:64` | `-fdefault-real-8` | **changes all default REAL to 8 bytes** — audit before using |
| `-i8` / `-xtypemap=integer:64` | `-fdefault-integer-8` | same caution |
| `-r16` | *(no direct equivalent)* | see `REAL*16` trap T-07 |
| `-dbl` | `-fdefault-real-8 -fdefault-double-8` | |
| `-automatic` | *(default in gfortran)* | Sun default was static; **use `-fno-automatic` to match Sun** |
| `-static` | `-fno-automatic` | locals static (Sun default behavior) |
| `-save` | `-fno-automatic` | |
| `-C` (bounds checking) | `-fcheck=all` or `-fcheck=bounds` | |
| `-u` | `-fimplicit-none` | |
| `-w` / `-w0` | `-w` | suppress all warnings |
| `-v` | `-v` | |
| `-#` | `-###` | dry-run command echo |
| `-dryrun` | `-###` | |
| `-c` | `-c` | |
| `-o name` | `-o name` | |
| `-I dir` | `-I dir` | module/include search |
| `-L dir` | `-L dir` | |
| `-l lib` | `-l lib` | |
| `-M dir` (module path) | `-J dir` (output) + `-I dir` (search) | gfortran separates output (`-J`) from search (`-I`) |
| `-moddir=dir` | `-J dir` | |
| `-include=…` | `-include` (GCC) | |
| `-ftrap=…` | `-ffpe-trap=…` | |
| `-fnonstop` | *(default)* | |
| `-fstore` | *(drop)* | |
| `-keeplib` | *(drop)* | |
| `-xia` / `-xinterval` | *(drop)* | Sun interval arithmetic; no gfortran equivalent |
| `-xcheck=…` | `-fcheck=…` | |
| `-xprofile=…` | `-fprofile-generate` / `-fprofile-use` | PGO |
| `-xdebuginfo` | `-g` | |
| `-g` | `-g` | |
| `-KPIC` | `-fPIC` | |
| `-Kpic` | `-fPIC` | |

### 1.3 Runtime / library flags

| Sun `f77` | gfortran | Notes |
|---|---|---|
| `-lF77` | *(drop)* | in `libgfortran` |
| `-lU77` | *(drop)* | gfortran GNU intrinsics cover it (see guide §4.1) |
| `-lsunmath` | `-lquadmath` (for quad) or C `<math.h>` shims | see guide §4.3 |
| `-lsunimath` | *(drop)* | native on x86_64 |
| `-lsunperf` | `-lopenblas -llapack` | `dnf install openblas-devel lapack-devel` |
| `-lmvec` | *(drop)* | glibc `libm` includes vector math |
| `-lsocket -lnsl` | *(drop)* | in glibc on Linux |
| `-lgen` | *(drop)* or `-lc` | `regcmp`/`regex` → POSIX `regcomp` |
| `-lelf` | *(drop unless used)* | `libelf` exists on RHEL: `dnf install elfutils-libelf-devel` |
| `-ldl` | `-ldl` | still needed for `dlopen` (or in glibc 2.34+, but RHEL 8 glibc 2.28 needs it) |
| `-lfast` | *(drop)* | |
| `-lmalloc` | *(drop)* | glibc malloc is fine |
| `-lthread` / `-lpthread` | `-lpthread` (or `-pthread`) | use `-pthread` on both compile and link |
| `-mt` / `-D_REENTRANT` | `-pthread` | |
| `-xopenmp` / `-openmp` | `-fopenmp` | |
| `-xalias=…` | `-fstrict-aliasing` / `-fno-strict-aliasing` | default to `-fno-strict-aliasing` for legacy C |

---

## 2. C compiler flags (`cc` → `gcc`)

| Sun `cc` | `gcc` | Notes |
|---|---|---|
| `-O`, `-O2`, `-O3`, `-O4`, `-O5` | `-O`, `-O2`, `-O3` | `-O4`/`-O5` → `-O3 -flto` |
| `-fast` | `-O3 -march=native` (avoid `-ffast-math` unless verified) | |
| `-Xa` (ANSI) | `-std=gnu89` (or `c89`) | |
| `-Xt` (transition) | `-std=gnu89` | |
| `-Xc` (strict ANSI) | `-std=c89 -pedantic` | |
| `-xc99` | `-std=gnu99` | |
| `-Kpic` / `-KPIC` | `-fPIC` | |
| `-v` | `-v` | |
| `-g` | `-g` | |
| `-#` / `-dryrun` | `-###` | |
| `-I dir` | `-I dir` | |
| `-L dir`, `-l lib` | same | |
| `-D name=def` | `-D name=def` | |
| `-U name` | `-U name` | |
| `-w` | `-w` | |
| `-erroff=…` | `-Wno-…` | |
| `-errtags` | `-fdiagnostics-show-option` (default) | |
| `-mt` | `-pthread` | |
| `-xCC` (keep comments) | `-C` (with `-E`) | |
| `-xinline=…` | `-finline-functions` | |
| `-xbuiltin=%all` | *(default at -O)* | |
| `-xlibmieee` | *(drop)* | |
| `-xlibmil` | *(drop)* | |
| `-xregs=no%appl` | *(drop)* | |
| `-xarch=…`, `-xchip=…`, `-xcache=…` | `-march=native -mtune=native` | |
| `-xprofile=…` | `-fprofile-generate` / `-fprofile-use` | |
| `-xcheck=…` | `-fsanitize=…` / `-fstack-protector-strong` | |
| `-Xstrconst` | *(drop)* | string literals const in `.rodata` by default |
| `-vdelxc` | *(drop)* | |
| `-features=…` | *(drop)* | |
| `-Qoption cc cg …` | *(drop)* | codegen backend options |
| `-Wc,arg` (pass to ld) | `-Wl,arg` | |
| `-xCC` | `-C` | |
| `-xustr=ascii_utf16_ushort` | *(drop)* | |

---

## 3. Linker flags

| Sun `ld` / driver | GNU `ld` / driver | Notes |
|---|---|---|
| `-z defs` | `-Wl,--no-undefined` | |
| `-z now` | `-Wl,-z,now` | |
| `-z lazy` | `-Wl,-z,lazy` | |
| `-z combreloc` | *(default)* | |
| `-h name` (soname) | `-Wl,-soname,name` | |
| `-R path` (rpath) | `-Wl,-rpath,path` | |
| `-s` (strip) | `-s` or `-Wl,-s` | |
| `-r` (relocatable) | `-r` | |
| `-e entry` | `-Wl,-e,entry` | |
| `-L dir`, `-l lib` | same | |
| `-static` | `-static` | |
| `-shared` | `-shared` | |
| `-G` (shared, Sun) | `-shared` | |
| `-m elf_sparcv9` | *(drop)* | GNU ld auto-detects elf_x86_64 |
| `-compat=5` | *(drop)* | |
| `-dl` | `-ldl` | |

---

## 4. Preprocessor / misc

| Sun | GNU | Notes |
|---|---|---|
| `f77 -E` / `cpp` | `gfortran -E` / `cpp` / `gcc -E` | For `.F` files gfortran runs the preprocessor automatically |
| `-Dname=def` | same | |
| `-F` (preprocess only) | `-E` | |
| `-fpp` | `gfortran -cpp` or `.F` extension | Sun `f77` used `fpp`; gfortran uses `cpp`-style |

---

## 5. Recommended baseline Makefile fragment

```make
FC      = gfortran
CC      = gcc
FFLAGS  = -std=legacy -fno-automatic -finit-local-zero -ffixed-line-length-none \
          -fno-range-check -frecord-marker=4 -O2 -g -fno-strict-aliasing \
          -Wall -Wno-unused-variable -Wno-unused-dummy-argument
CFLAGS  = -std=gnu89 -O2 -g -fno-strict-aliasing -fPIC -Wall
LDFLAGS =
LDLIBS  = -lm
# Link with FC so libgfortran is included:
LINK    = $(FC)

%.o: %.f
	$(FC) $(FFLAGS) -c $< -o $@

%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

prog: $(OBJS)
	$(LINK) $(FFLAGS) $(LDFLAGS) -o $@ $(OBJS) $(LDLIBS)
```

## 6. Flag-removal checklist

After translation, **delete** these Sun-only flags entirely (they have no GNU
equivalent and are SPARC-specific):

`-xarch`, `-xchip`, `-xcache`, `-xtarget`, `-xregs`, `-xlibmieee`, `-xlibmil`,
`-xia`, `-xinterval`, `-xprofile=collect`, `-Qoption`, `-features`, `-erroff`,
`-errtags`, `-Xstrconst`, `-vdelxc`, `-compat=5`, `-m elf_sparcv9`, `-keeplib`,
`-fstore`, `-moddir` (use `-J`), `-M` (use `-I`/`-J`), `-fnonstd` (use
`-ffpe-trap`), `-fns`, `-misalign`, `-dalign`, `-xcheck` (use `-fcheck` /
`-fsanitize`), `-xdebuginfo` (use `-g`), `-xinline` (use `-finline-functions`),
`-xbuiltin`, `-xustr`, `-Xa/-Xt/-Xc` (use `-std=`), `-F` (use `-E`), `-fpp`
(use `-cpp`).