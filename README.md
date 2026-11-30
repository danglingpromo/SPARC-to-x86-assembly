# f77-to-gfortran

**Porting complex Fortran + C software from UltraSPARC v9 / Solaris (Sun WorkShop `f77`) to modern x86_64 Linux (RHEL 8, `gfortran` + `gcc`).**

This repository is a technical guide intended to be consumed by an AI coding agent
(or a human systems programmer) as the authoritative playbook for executing such a
port. It is written prescriptively: follow the phases in order, apply the flag
mappings mechanically, and use the checklists to verify each stage before moving on.

- [`PORTING_GUIDE.md`](PORTING_GUIDE.md) — the full guide (start here)
- [`FLAG_MAPPING.md`](FLAG_MAPPING.md) — Sun `f77`/`cc` → `gfortran`/`gcc` flag tables
- [`ABI_AND_LINKAGE.md`](ABI_AND_LINKAGE.md) — name mangling, C interop, calling conventions
- [`SOLARIS_TRAPS.md`](SOLARIS_TRAPS.md) — Solaris/SPARC-specific code patterns and their Linux fixes
- [`CHECKLISTS.md`](CHECKLISTS.md) — phase-by-phase acceptance checklists

## Scope assumptions

- Source: Fortran 77 (possibly with Sun/`f77` extensions and some Fortran 90
  constructs compiled in F77 mode) plus C (K&R and/or ANSI), possibly with
  `f77`/`cc` mixed linking, `libF77`/`libU77`/`libsunmath`/`libsunimath` usage,
  and Sun-specific system calls.
- Target: RHEL 8.x (glibc 2.28), `gcc`/`gfortran` from AppStream (8.5) or newer
  toolsets (`gcc-toolset-12`+), x86_64, little-endian, LP64.
- Build system: legacy Makefiles (possibly `make` + `f77`-specific rules), which
  will be modernized minimally — not rewritten.

## Non-goals

- Rewriting the application logic or modernizing the Fortran dialect beyond what
  the compiler forces.
- Supporting 32-bit x86 targets (see `ABI_AND_LINKAGE.md` for the `-m32` escape hatch).
- Cross-compilation; the target build happens natively on x86_64 RHEL 8.