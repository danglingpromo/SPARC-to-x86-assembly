"""Compile -> normalize -> assemble -> link -> RUN.

These are the only tests that prove the emitted assembly behaves correctly, so
they catch the whole class of bugs static inspection cannot: wrong slot
placement, a restore after leave, a shifted stack offset. Skipped when gcc is
unavailable.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

from f77port import asmparse, normalize

GCC = shutil.which("gcc")
GFORTRAN = shutil.which("gfortran")
SHIM_C = pathlib.Path(__file__).resolve().parents[1] / "shims" / "sun_libm_shim.c"

needs_gcc = pytest.mark.skipif(GCC is None, reason="gcc not available")
needs_gfortran = pytest.mark.skipif(GFORTRAN is None,
                                    reason="gfortran not available")

#: Two epilogue styles at once: a real loop (has locals) and a leaf.
C_SRC = r"""
#include <math.h>
double loop_sum(const double *x, int n, double s) {
    double a = 0.0;
    for (int i = 0; i < n; i++) a = a + x[i]*s;
    return a;
}
double with_tc(double v) { return exp(v) + sin(v); }
double leaf(double a) { return a * 2.0 + 1.0; }
"""

RUN_SRC = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
extern double loop_sum(const double*, int, double);
extern double with_tc(double);
extern double leaf(double);
int main(void) {
    double x[4] = {1,2,3,4};
    printf("%.17g\n", loop_sum(x,4,0.5));
    printf("%.17g\n", leaf(3.0));
    printf("%.17g\n", with_tc(1.0));
    /* Compare by bits: main() runs with the default MXCSR, but a floating
       comparison of a denormal against 0.0 is the thing under test. */
    volatile double t = 1e-310;
    double d[1] = {t};
    double den = loop_sum(d,1,1.0);
    uint64_t bits; memcpy(&bits, &den, sizeof bits);
    int is_den = ((bits >> 52) & 0x7ff) == 0 && (bits & ((1ULL<<52)-1)) != 0;
    printf("%d\n", is_den);
    return 0;
}
"""

MANY_F = """\
      SUBROUTINE MANY(A,B,C,D,E,F,G,H,R)
      REAL A,B,C,D,E,F,G,H,R
      R = (A*B + C*D) + (E*F + G*H)
      RETURN
      END
"""

MANY_MAIN_F = """\
      PROGRAM M
      REAL Y
      CALL MANY(1.,2.,3.,4.,5.,6.,7.,8.,Y)
      WRITE(*,'(F8.2)') Y
      END
"""


def run(*cmd, cwd=None, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if check:
        assert r.returncode == 0, f"{cmd}: {r.stderr}"
    return r


def build_guarded(d, source_name="n.c", norm_name="n.f77port.s"):
    """Compile C to asm with the audit flags, normalize, and write it back."""
    asm = d / "n.x86.s"
    run(GCC, "-O1", "-g", "-fno-omit-frame-pointer", "-ffp-contract=off",
        "-fno-tree-vectorize", "-mfpmath=sse", "-march=x86-64",
        "-S", source_name, "-o", asm.name, cwd=d)
    res = normalize.normalize(asm.read_text(), shim_calls=True)
    assert res.verify is not None, res.unsupported
    assert res.verify.ok, res.verify.problems
    norm = d / norm_name
    norm.write_text(res.text)
    return res, norm


def link_and_run(d, norm_name="n.f77port.s", run_src="run.c", exe="./run"):
    run(GCC, "-c", norm_name, "-o", "n.o", cwd=d)
    run(GCC, "-O2", "-fPIC", "-c", str(SHIM_C), "-o", "shim.o", cwd=d)
    run(GCC, "-o", exe.lstrip("./"), run_src, "n.o", "shim.o", "-lm", cwd=d)
    r = run(exe, cwd=d)
    return r.stdout.split()


@needs_gcc
class TestRuntimeBehaviour:
    @pytest.fixture()
    def built(self, tmp_path):
        (tmp_path / "n.c").write_text(C_SRC)
        (tmp_path / "run.c").write_text(RUN_SRC)
        build_guarded(tmp_path)
        return tmp_path

    def test_plain_arithmetic_and_transcendental(self, built):
        out = link_and_run(built)
        assert out[0] == "5", f"loop_sum wrong: {out}"
        assert out[1] == "7", f"leaf wrong: {out}"
        # exp(1)+sin(1), asserted loosely on purpose. This call goes through
        # shims/sun_libm_shim.c, which forwards to whatever libm is linked.
        # Pinning the exact glibc value would break the day the shim is replaced
        # with a Sun-matching kernel -- which is what the shim exists for. What
        # this test is for is that the object links and runs.
        assert float(out[2]) == pytest.approx(3.5597528132669414, rel=1e-6)

    def test_denormal_not_flushed(self, built):
        out = link_and_run(built)
        assert out[3] == "1", "denormal flushed: MXCSR guard not effective"

    def test_guard_never_shifts_rsp(self, built):
        """A guard must not adjust %rsp.

        Reserving its slots with `subq $16, %rsp` shifts every %rsp-relative
        offset the compiler emitted: stack-passed arguments, spills, outgoing
        call slots. It assembled, linked, ran, and returned 0.0 where the plain
        build returned 2.65625 -- a silent wrong answer, the worst outcome for a
        numerics tool.
        """
        text = (built / "n.f77port.s").read_text()
        instr = [(ln.mnemonic, [o.strip() for o in ln.operands])
                 for ln in asmparse.parse(text, asmparse.X86)
                 if ln.kind is asmparse.Kind.INSTR]
        for i, (m, ops) in enumerate(instr):
            if m not in ("subq", "sub", "addq", "add") or len(ops) != 2:
                continue
            if ops[1] != "%rsp":
                continue
            for wm, wo in instr[i + 1:i + 3]:
                if wm == "stmxcsr" and len(wo) == 1 and "%rsp" in wo[0]:
                    pytest.fail(f"guard stores {wo[0]} after adjusting %rsp, so "
                                f"every stack offset in the function is wrong")

    def test_caller_mxcsr_restored(self, built):
        """The guard restores the caller's control word, not leaves its own."""
        (built / "run.c").write_text(r"""
#include <stdio.h>
extern double leaf(double);
static unsigned getcsr(void){unsigned c;__asm__ volatile("stmxcsr %0":"=m"(c));return c;}
int main(void){
    unsigned int csr;
    __asm__ volatile("stmxcsr %0":"=m"(csr));
    csr |= 0x8000;                     /* FTZ on */
    __asm__ volatile("ldmxcsr %0"::"m"(csr));
    unsigned before = getcsr();
    leaf(1.0);
    unsigned after = getcsr();
    printf("%d\n", before == after ? 1 : 0);
    return 0;
}
""")
        assert link_and_run(built)[0] == "1", "caller MXCSR not restored"


@needs_gcc
@needs_gfortran
class TestStackArguments:
    """A subroutine with more arguments than registers must still work.

    Arguments 7+ arrive on the stack, addressed at fixed positive %rsp offsets,
    so any guard-induced shift makes them read garbage.
    """

    def test_eight_arguments_survive_the_guard(self, tmp_path):
        (tmp_path / "s.f").write_text(MANY_F)
        (tmp_path / "main.f").write_text(MANY_MAIN_F)
        run(GFORTRAN, "-O1", "-fno-omit-frame-pointer", "-ffp-contract=off",
            "-fno-tree-vectorize", "-mfpmath=sse", "-march=x86-64",
            "-S", "s.f", "-o", "s.x86.s", cwd=tmp_path)

        res = normalize.normalize((tmp_path / "s.x86.s").read_text())
        assert res.verify.ok, res.verify.problems
        assert len(res.notes) == 0, f"guard skipped on a framed function: {res.notes}"
        (tmp_path / "s.f77port.s").write_text(res.text)

        run(GCC, "-c", "s.f77port.s", "-o", "s.o", cwd=tmp_path)
        run(GFORTRAN, "main.f", "s.o", "-o", "run", cwd=tmp_path)
        # 1*2+3*4 = 14 ; 5*6+7*8 = 86 ; total 100
        assert run("./run", cwd=tmp_path).stdout.strip() == "100.00"


FTZ_DRIVER = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
extern double div_inside(double, double);
int main(void){
    unsigned int csr;
    __asm__ volatile("stmxcsr %0":"=m"(csr));
    csr |= 0x8040; csr |= 0x6000;      /* FTZ|DAZ + round-toward-zero */
    __asm__ volatile("ldmxcsr %0"::"m"(csr));
    volatile double num = 1e-300, den = 1e10;
    double r = div_inside(num, den);   /* 1e-310 produced inside the guard */
    uint64_t bits; memcpy(&bits, &r, sizeof bits);
    /* A denormal has exponent 0 and a nonzero mantissa. */
    int is_denormal = ((bits >> 52) & 0x7ff) == 0 && (bits & ((1ULL<<52)-1)) != 0;
    printf("%d\n", is_denormal);
    return 0;
}
"""


@needs_gcc
class TestCallerControlWord:
    def test_guard_overrides_a_hostile_caller(self, tmp_path):
        """A caller with FTZ/DAZ set must still get gradual underflow inside.

        The denormal is produced *inside* the guarded function and the bits are
        inspected without a floating comparison: main() has DAZ set, so any
        `r > 0.0` test performed there would itself treat the denormal as zero.
        """
        (tmp_path / "n.c").write_text(
            "double div_inside(double a, double b) { return a / b; }\n")
        (tmp_path / "run.c").write_text(FTZ_DRIVER)
        run(GCC, "-O1", "-g", "-fno-omit-frame-pointer", "-ffp-contract=off",
            "-mfpmath=sse", "-march=x86-64",
            "-S", "n.c", "-o", "n.x86.s", cwd=tmp_path)

        res = normalize.normalize((tmp_path / "n.x86.s").read_text())
        assert res.verify.ok, res.verify.problems
        (tmp_path / "n.f77port.s").write_text(res.text)

        assert link_and_run(tmp_path)[0] == "1", \
            "denormal was flushed: the guard did not clear FTZ/DAZ"


LEAF_C = "double tiny(double a){ return a / 1e300; }\n"

LEAF_DRIVER = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
extern double tiny(double);
int main(void){
  unsigned int csr = 0x9FC0;               /* FTZ + DAZ + round-toward-zero */
  __asm__ volatile("ldmxcsr %0"::"m"(csr));
  double r = tiny(1e-10);                  /* ~1e-310: a denormal */
  uint64_t v; memcpy(&v, &r, 8);
  printf("%d\n", (v & 0x000FFFFFFFFFFFFFull) != 0);
  __asm__ volatile("stmxcsr %0":"=m"(csr));
  printf("%d\n", (csr & 0x8000) != 0);
  return 0;
}
"""


@needs_gcc
class TestLeafRedZoneGuard:
    """Leaf functions have no frame pointer, so the red zone is the only safe
    storage. The naive `subq $16, %rsp` plus %rsp-relative slots shifts every
    stack offset in the function.
    """

    def test_denormal_preserved_and_caller_restored(self, tmp_path):
        (tmp_path / "l.c").write_text(LEAF_C)
        (tmp_path / "m.c").write_text(LEAF_DRIVER)
        run(GCC, "-O1", "-fno-omit-frame-pointer", "-ffp-contract=off",
            "-fno-tree-vectorize", "-mfpmath=sse", "-march=x86-64",
            "-S", "l.c", "-o", "l.s", cwd=tmp_path)

        res = normalize.normalize((tmp_path / "l.s").read_text())
        assert res.verify.ok, res.verify.problems
        assert len(res.notes) == 0, f"leaf guard declined: {res.notes}"
        assert "-8(%rsp)" in res.text, "leaf guard should use the red zone"
        assert "subq\t$16, %rsp" not in res.text, "leaf guard must not move %rsp"
        (tmp_path / "l.norm.s").write_text(res.text)

        run(GCC, "-c", "l.norm.s", "-o", "l.o", cwd=tmp_path)
        run(GCC, "-O1", "m.c", "l.o", "-o", "run", cwd=tmp_path)
        out = run("./run", cwd=tmp_path).stdout.split()
        assert out[0] == "1", "denormal flushed: red-zone guard did not clear FTZ"
        assert out[1] == "1", "caller's FTZ bit not restored after return"

    def test_declines_when_the_compiler_already_uses_the_red_zone(self):
        """Refusing is the correct behaviour: clobbering the compiler's slots
        would corrupt data it is still using."""
        asm = ("\t.globl\tf_\n"
               "f_:\n"
               ".LFB0:\n"
               "\t.cfi_startproc\n"
               "\tmovsd\t-16(%rsp), %xmm0\n"
               "\taddsd\t%xmm1, %xmm0\n"
               "\tret\n"
               "\t.cfi_endproc\n")
        res = normalize.normalize(asm)
        assert res.notes, "should have declined with a note"
        assert "red zone" in res.notes[0]
        assert "stmxcsr" not in res.text


FMA_FORTRAN = """
      DOUBLE PRECISION FUNCTION POLY(A, B, C)
      DOUBLE PRECISION A, B, C
      POLY = A*B + C
      END
"""

FMA_DRIVER = r"""
#include <stdio.h>
#include <string.h>
extern double poly_(double*, double*, double*);
int main(void){
    unsigned long long ab = 0x3FF0000000000001ULL;  /* 1 + 2^-52 */
    unsigned long long bb = 0x3FEFFFFFFFFFFFFFULL;  /* 1 - 2^-52 */
    double a, b, c = -1.0;
    memcpy(&a, &ab, 8); memcpy(&b, &bb, 8);
    printf("%.20g\n", poly_(&a, &b, &c));
    return 0;
}
"""


@needs_gcc
class TestFmaSplitEquivalence:
    """The whole point of the tool, measured.

    `A*B + C` compiled with FMA contracts two roundings into one and gives a
    different answer than the SPARC reference. After normalize it must match the
    two-rounding value exactly.
    """

    def test_split_matches_two_roundings(self, tmp_path):
        (tmp_path / "fma.f").write_text(FMA_FORTRAN)
        (tmp_path / "t.c").write_text(FMA_DRIVER)
        run(GCC, "-O2", "-march=native", "-ffp-contract=fast",
            "-fno-tree-vectorize", "-S", "fma.f", "-o", "fma.fma.s",
            cwd=tmp_path)
        assert "madd" in (tmp_path / "fma.fma.s").read_text(), \
            "the compiler emitted no FMA, so there is nothing to split"

        res = normalize.normalize((tmp_path / "fma.fma.s").read_text())
        assert res.verify.ok, res.verify.problems
        assert "madd" not in res.text
        (tmp_path / "fma.split.s").write_text(res.text)

        for asm, obj in (("fma.fma.s", "fma.fma.o"),
                         ("fma.split.s", "fma.split.o")):
            run(GCC, "-c", asm, "-o", obj, cwd=tmp_path)

        outs = {}
        for obj, exe in (("fma.fma.o", "t_fma"), ("fma.split.o", "t_split")):
            run(GCC, "-o", exe, "t.c", obj, cwd=tmp_path)
            outs[exe] = run(f"./{exe}", cwd=tmp_path).stdout.strip()

        # Fused gives ~1.11e-16; two roundings give exactly 0.
        assert float(outs["t_fma"]) != 0.0, \
            "the FMA build matched, so the test would be vacuous"
        assert float(outs["t_split"]) == 0.0


@needs_gcc
@needs_gfortran
class TestNativeGfortranPath:
    """End to end through the CLI with the real gfortran front-end."""

    def test_pair_normalizes_compiles_and_exports_the_symbol(self, tmp_path,
                                                            run_cli,
                                                            fixtures_dir,
                                                            monkeypatch):
        (tmp_path / "sax.f").write_text(
            "      SUBROUTINE SAXPY(N, S, X, A)\n"
            "      INTEGER N, I\n"
            "      DOUBLE PRECISION S, X(*), A(*)\n"
            "      DO 10 I = 1, N\n"
            "        A(I) = A(I) + X(I)*S\n"
            "   10 CONTINUE\n"
            "      RETURN\n"
            "      END\n")
        norm = tmp_path / "sax.f77port.s"
        obj = tmp_path / "sax.f77port.o"
        code, out, err = run_cli(
            ["pair", str(tmp_path / "sax.f"),
             str(fixtures_dir / "sample.sparc.s"),
             "--sun=-g -O -KPIC -DSYSV",
             "--out-asm", str(tmp_path / "sax.x86.s"),
             "--out-normalized", str(norm),
             "--compile", "--no-prompt"],
            cwd=tmp_path)
        assert code == 0, out + err
        assert "ratio check" in out
        assert "stmxcsr" in norm.read_text()
        assert obj.is_file(), "object not produced"
        assert "T saxpy_" in run("nm", str(obj)).stdout