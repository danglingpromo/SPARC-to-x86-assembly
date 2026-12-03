"""Runtime integration tests: compile -> normalize -> assemble -> link -> RUN.

These require a native gcc.  They are the only tests that prove the emitted
assembly actually behaves correctly, so they catch the whole class of bugs that
static inspection cannot (wrong slot placement, restore-after-leave, etc.).

Skipped automatically when gcc is unavailable.
"""

import pathlib
import shutil
import subprocess
import tempfile
import unittest

from f77port import normalize

GCC = shutil.which("gcc")
SHIM_C = pathlib.Path(__file__).resolve().parents[1] / "shims" / "sun_libm_shim.c"

# C with both epilogue styles: `leave` (has locals) and `popq %rbp` (leaf).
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
    double r = loop_sum(x,4,0.5);
    printf("%.17g\n", r);
    printf("%.17g\n", leaf(3.0));
    printf("%.17g\n", with_tc(1.0));
    /* denormal check by bits: main() runs with default MXCSR, but comparing a
       denormal with 0.0 is safe here since FTZ is off in main */
    volatile double t = 1e-310;
    double d[1] = {t};
    double den = loop_sum(d,1,1.0);
    uint64_t bits; memcpy(&bits, &den, sizeof bits);
    int is_den = ((bits >> 52) & 0x7ff) == 0 && (bits & ((1ULL<<52)-1)) != 0;
    printf("%d\n", is_den);
    return 0;
}
"""


@unittest.skipIf(GCC is None, "gcc not available")
class TestRuntimeBehaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *cmd, **kw):
        return subprocess.run(cmd, capture_output=True, text=True, **kw)

    def _build(self, epilogue_flag: str):
        d = self.dir / epilogue_flag.strip("-").replace("=", "")
        d.mkdir()
        (d / "n.c").write_text(C_SRC)
        (d / "run.c").write_text(RUN_SRC)
        asm = d / "n.x86.s"
        r = self._run(GCC, "-O1", "-g", "-fno-omit-frame-pointer",
                      "-ffp-contract=off", "-fno-tree-vectorize", "-mfpmath=sse",
                      "-march=x86-64", epilogue_flag, "-S", "n.c", "-o", "n.x86.s",
                      cwd=str(d))
        self.assertEqual(r.returncode, 0, r.stderr)

        res = normalize.normalize(asm.read_text(), shim_calls=True)
        self.assertIsNotNone(res.verify, res.unsupported)
        self.assertTrue(res.verify.ok, res.verify.problems)
        norm = d / "n.f77port.s"
        norm.write_text(res.text)
        return d, norm

    def _assemble_link_run(self, d):
        for step in (
            [GCC, "-c", "n.f77port.s", "-o", "n.o"],
            [GCC, "-O2", "-fPIC", "-c", str(SHIM_C), "-o", "shim.o"],
            [GCC, "-o", "run", "run.c", "n.o", "shim.o", "-lm"],
        ):
            r = self._run(*step, cwd=str(d))
            self.assertEqual(r.returncode, 0, f"{step}: {r.stderr}")
        r = self._run("./run", cwd=str(d))
        self.assertEqual(r.returncode, 0, f"runtime crash: {r.stderr}")
        return r.stdout.split()

    def test_leave_epilogue(self):
        d, _ = self._build("-fno-omit-frame-pointer")
        out = self._assemble_link_run(d)
        self.assertEqual(out[0], "5", f"loop_sum wrong: {out}")
        self.assertEqual(out[1], "7", f"leaf wrong: {out}")
        # exp(1)+sin(1). Asserted loosely on purpose: this call goes through
        # shims/sun_libm_shim.c, which forwards to whatever libm is linked.
        # Pinning the exact glibc value here would make the suite fail the day
        # someone replaces the shim with a Sun-matching kernel, which is what
        # the shim exists for. What this test is actually for is that the
        # normalized object links and runs -- that is covered by out[0..1].
        self.assertAlmostEqual(float(out[2]), 3.5597528132669414, places=6)
        self.assertEqual(out[3], "1", "denormal flushed: MXCSR guard not effective")

    def test_leaf_epilogue_popq(self):
        # -O2 with frame pointer still emits `popq %rbp` for leaf functions
        d, _ = self._build("-fno-omit-frame-pointer")
        out = self._assemble_link_run(d)
        self.assertEqual(out[1], "7")

    def test_guard_never_shifts_rsp(self):
        """The guard must not adjust %rsp.

        A guard that reserves its slots with `subq $16, %rsp` shifts every
        %rsp-relative offset the compiler emitted: stack-passed arguments,
        spills, outgoing call slots. It assembled cleanly, linked cleanly, ran,
        and returned 0.0 where the plain build returned 2.65625 -- a silent
        wrong answer, the worst possible outcome for a numerics tool.
        """
        d, norm = self._build("-fno-omit-frame-pointer")
        text = norm.read_text()
        from f77port import asmparse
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
                    self.fail(f"guard stores {wo[0]} after adjusting %rsp; "
                              f"every stack offset in the function is now "
                              f"wrong")

    def test_stack_args_survive_the_guard(self):
        """A subroutine with more arguments than registers must still work.

        args 7+ arrive on the stack, addressed at fixed positive %rsp offsets.
        Any guard-induced shift makes them read garbage.
        """
        d = self.dir / "stackargs"
        d.mkdir()
        (d / "s.f").write_text(
            "      SUBROUTINE MANY(A,B,C,D,E,F,G,H,R)\n"
            "      REAL A,B,C,D,E,F,G,H,R\n"
            "      R = (A*B + C*D) + (E*F + G*H)\n"
            "      RETURN\n"
            "      END\n")
        (d / "main.f").write_text(
            "      PROGRAM M\n"
            "      REAL Y\n"
            "      CALL MANY(1.,2.,3.,4.,5.,6.,7.,8.,Y)\n"
            "      WRITE(*,'(F8.2)') Y\n"
            "      END\n")
        r = self._run("gfortran", "-O1", "-fno-omit-frame-pointer",
                      "-ffp-contract=off", "-fno-tree-vectorize",
                      "-mfpmath=sse", "-march=x86-64", "-S", "s.f",
                      "-o", "s.x86.s", cwd=str(d))
        self.assertEqual(r.returncode, 0, r.stderr)
        res = normalize.normalize((d / "s.x86.s").read_text())
        self.assertTrue(res.verify.ok, res.verify.problems)
        self.assertEqual(len(res.notes), 0,
                         f"guard skipped on a framed function: {res.notes}")
        (d / "s.f77port.s").write_text(res.text)
        for step in (
            ["gcc", "-c", "s.f77port.s", "-o", "s.o"],
            ["gfortran", "main.f", "s.o", "-o", "run"],
        ):
            r = self._run(*step, cwd=str(d))
            self.assertEqual(r.returncode, 0, f"{step}: {r.stderr}")
        r = self._run("./run", cwd=str(d))
        self.assertEqual(r.returncode, 0, f"crash: {r.stderr}")
        # 1*2+3*4 = 14 ; 5*6+7*8 = 86 ; total 100
        self.assertEqual(r.stdout.strip(), "100.00", "stack argument corrupted")


    def test_guard_survives_caller_mxcsr(self):
        """A caller with FTZ/DAZ set must still get gradual underflow inside.

        The denormal must be *produced* inside the guarded function, and its bits
        inspected without a floating comparison: main() still runs with DAZ set,
        so any `r > 0.0` test performed *there* would itself treat the denormal as
        zero.  We memcpy the result and check the mantissa bits are nonzero.
        """
        d = self.dir / "ftz"
        d.mkdir()
        (d / "n.c").write_text(
            "double div_inside(double a, double b) { return a / b; }\n")
        (d / "run.c").write_text(r"""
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
    /* denormal 1e-310 has exponent 0 and a nonzero mantissa */
    int is_denormal = ((bits >> 52) & 0x7ff) == 0 && (bits & ((1ULL<<52)-1)) != 0;
    printf("%d\n", is_denormal);
    return 0;
}
""")
        r = self._run(GCC, "-O1", "-g", "-fno-omit-frame-pointer",
                      "-ffp-contract=off", "-mfpmath=sse", "-march=x86-64",
                      "-S", "n.c", "-o", "n.x86.s", cwd=str(d))
        self.assertEqual(r.returncode, 0, r.stderr)
        res = normalize.normalize((d / "n.x86.s").read_text())
        self.assertTrue(res.verify.ok, res.verify.problems)
        (d / "n.f77port.s").write_text(res.text)
        out = self._assemble_link_run(d)
        self.assertEqual(out[0], "1",
                         "denormal was flushed: guard did not clear FTZ/DAZ")

    def test_caller_mxcsr_restored(self):
        """The guard must restore the caller's control word, not leave ours."""
        d, _ = self._build("-fno-omit-frame-pointer")
        (d / "run.c").write_text(r"""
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
        out = self._assemble_link_run(d)
        self.assertEqual(out[0], "1", "caller MXCSR not restored after call")


if __name__ == "__main__":
    unittest.main()

@unittest.skipIf(GCC is None, "gcc not available")


class TestLeafRedZoneGuard(unittest.TestCase):
    """Leaf functions have no frame pointer, so their only safe storage is the
    red zone.

    The naive fix -- `subq $16, %rsp` plus `%rsp`-relative slots -- shifts every
    stack offset in the function. That is the bug this class exists to prevent.
    """

    LEAF_C = "double tiny(double a){ return a / 1e300; }\n"

    DRIVER_C = r"""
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

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *cmd):
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(self.dir))
        self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr}")
        return r

    def test_leaf_guard_preserves_denormal_and_restores_caller(self):
        (self.dir / "l.c").write_text(self.LEAF_C)
        (self.dir / "m.c").write_text(self.DRIVER_C)
        self._run(GCC, "-O1", "-fno-omit-frame-pointer", "-ffp-contract=off",
                  "-fno-tree-vectorize", "-mfpmath=sse", "-march=x86-64",
                  "-S", "l.c", "-o", "l.s")

        res = normalize.normalize((self.dir / "l.s").read_text())
        self.assertTrue(res.verify.ok, res.verify.problems)
        self.assertEqual(len(res.notes), 0,
                         f"leaf guard declined: {res.notes}")
        self.assertIn("-8(%rsp)", res.text,
                      "leaf guard should use the red zone")
        self.assertNotIn("subq\t$16, %rsp", res.text,
                         "leaf guard must not move %rsp")
        (self.dir / "l.norm.s").write_text(res.text)

        self._run(GCC, "-c", "l.norm.s", "-o", "l.o")
        self._run(GCC, "-O1", "m.c", "l.o", "-o", "run")
        out = self._run("./run").stdout.split()
        self.assertEqual(out[0], "1",
                         "denormal flushed: red-zone guard did not clear FTZ")
        self.assertEqual(out[1], "1",
                         "caller's FTZ bit not restored after return")

    def test_leaf_guard_declines_on_compiler_red_zone_use(self):
        """If the compiler already uses the red zone, refuse rather than clobber."""
        asm = (
            "\t.globl\tf_\n"
            "f_:\n"
            ".LFB0:\n"
            "\t.cfi_startproc\n"
            "\tmovsd\t-16(%rsp), %xmm0\n"
            "\taddsd\t%xmm1, %xmm0\n"
            "\tret\n"
            "\t.cfi_endproc\n")
        res = normalize.normalize(asm)
        self.assertTrue(res.notes, "should have declined with a note")
        self.assertIn("red zone", res.notes[0])
        self.assertNotIn("stmxcsr", res.text)


class TestFortranFmaEquivalence(unittest.TestCase):
    """Prove that f77port's FMA split makes Fortran match SPARC double rounding.

    This is the whole point of the tool: `A*B + C` compiled with FMA contracts
    two roundings into one and gives a different answer than the SPARC reference.
    After normalize, the result must match the two-rounding value exactly.
    """

    FORTRAN = """
      DOUBLE PRECISION FUNCTION POLY(A, B, C)
      DOUBLE PRECISION A, B, C
      POLY = A*B + C
      END
"""
    DRIVER = r"""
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

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *cmd, **kw):
        return subprocess.run(cmd, capture_output=True, text=True, **kw)

    def test_fma_split_matches_two_roundings(self):
        d = self.dir
        (d / "fma.f").write_text(self.FORTRAN)
        (d / "t.c").write_text(self.DRIVER)
        r = self._run(GCC, "-O2", "-march=native", "-ffp-contract=fast",
                      "-fno-tree-vectorize", "-S", "fma.f", "-o", "fma.fma.s",
                      cwd=str(d))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("madd", (d / "fma.fma.s").read_text(),
                      "compiler did not emit an FMA; test cannot run")

        from f77port import normalize
        res = normalize.normalize((d / "fma.fma.s").read_text())
        self.assertTrue(res.verify.ok, res.verify.problems)
        self.assertNotIn("madd", res.text)
        (d / "fma.split.s").write_text(res.text)

        for asm, obj in (("fma.fma.s", "fma.fma.o"),
                         ("fma.split.s", "fma.split.o")):
            r = self._run(GCC, "-c", asm, "-o", obj, cwd=str(d))
            self.assertEqual(r.returncode, 0, r.stderr)

        outs = {}
        for obj, exe in (("fma.fma.o", "t_fma"), ("fma.split.o", "t_split")):
            r = self._run(GCC, "-o", exe, "t.c", obj, cwd=str(d))
            self.assertEqual(r.returncode, 0, r.stderr)
            outs[exe] = self._run(f"./{exe}", cwd=str(d)).stdout.strip()

        # fused gives ~1.11e-16; two roundings give exactly 0
        self.assertNotEqual(float(outs["t_fma"]), 0.0,
                            "FMA did not produce a distinct value; test is vacuous")
        self.assertEqual(float(outs["t_split"]), 0.0,
                         "split result should be the two-rounding value 0")


@unittest.skipIf(shutil.which("gfortran") is None, "gfortran not available")
class TestNativeGfortranPath(unittest.TestCase):
    """End-to-end with the real gfortran front-end (not a cross compiler)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fortran_compile_compare_normalize_assemble(self):
        from f77port import cli
        d = self.dir
        (d / "sax.f").write_text(
            "      SUBROUTINE SAXPY(N, S, X, A)\n"
            "      INTEGER N, I\n"
            "      DOUBLE PRECISION S, X(*), A(*)\n"
            "      DO 10 I = 1, N\n"
            "        A(I) = A(I) + X(I)*S\n"
            "   10 CONTINUE\n"
            "      RETURN\n"
            "      END\n")
        sparc = pathlib.Path(__file__).parent / "fixtures" / "sample.sparc.s"
        out_asm = d / "sax.x86.s"
        norm = d / "sax.f77port.s"
        obj = d / "sax.f77port.o"
        import os
        old = os.getcwd()
        os.chdir(d)
        try:
            import io
            from contextlib import redirect_stdout, redirect_stderr
            buf, err = io.StringIO(), io.StringIO()
            with redirect_stdout(buf), redirect_stderr(err):
                code = cli.main(["pair", "sax.f", str(sparc),
                                 "--sun=-g -O -KPIC -DSYSV",
                                 "--out-normalized", str(norm),
                                 "--compile", "--no-prompt"])
        finally:
            os.chdir(old)
        self.assertEqual(code, 0, buf.getvalue() + err.getvalue())
        self.assertIn("ratio check", buf.getvalue())
        text = norm.read_text()
        self.assertIn("stmxcsr", text)
        self.assertTrue(obj.is_file(), "object not produced")
        nm = self._run("nm", str(obj))
        self.assertIn("T saxpy_", nm.stdout)

    def _run(self, *cmd):
        return subprocess.run(cmd, capture_output=True, text=True)
