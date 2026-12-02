"""10,000-iteration drift tests: do long loops stay consistent to 1e-6?

Long float loops are where ulp-level differences compound into visible drift.
These tests compile the *same* Fortran source three ways and compare the
results after 10,000 iterations:

    ref    -O1 -ffp-contract=off -fno-tree-vectorize -mfpmath=sse -march=x86-64
           the numerical behaviour our audit set aims for (SPARC-equivalent:
           one rounding per operation, no FMA, no vector reordering)
    fma    -O2 -march=native -ffp-contract=fast   (the "wrong" build)
    split  fma assembly after `f77port normalize`   (the tool fixes it)

The guarantees asserted are:

1. **split == ref, bit for bit** on every routine, at 10,000 iterations.
   This is stronger than the 1e-6 requirement and is what the tool exists for.
2. **fma != ref** on at least one routine -- proving the test is not vacuous and
   that FMA contraction really does move long-loop results.
3. Whatever does diverge stays **within 1e-6 relative** -- the stated tolerance.

If a future platform changes behaviour, the assertion that matters most for the
port is #1: after normalization the long loop is indistinguishable from the
two-rounding reference.
"""

import pathlib
import shutil
import subprocess
import tempfile
import unittest

from f77port import normalize

GCC = shutil.which("gcc")
GFORTRAN = shutil.which("gfortran")

LOOPS = 10000

FORTRAN = f"""
      SUBROUTINE ACCUM(N, X, S)
C     single-precision accumulation: the classic drift case
      INTEGER N, I
      REAL X(*), S
      S = 0.0
      DO 10 I = 1, N
        S = S + X(I)
   10 CONTINUE
      RETURN
      END

      DOUBLE PRECISION FUNCTION ITERMAP(N, A, B, X0)
C     x <- x*a + b : multiply-add, contracts to FMA, compounds every iteration
      INTEGER N, I
      DOUBLE PRECISION A, B, X, X0
      X = X0
      DO 10 I = 1, N
        X = X*A + B
   10 CONTINUE
      ITERMAP = X
      END

      DOUBLE PRECISION FUNCTION VERLET(N, D0, DT)
C     x <- x - d*dt : subtractive, no FMA, should agree everywhere
      INTEGER N, I
      DOUBLE PRECISION D0, DT, X
      X = 1.0D0
      DO 10 I = 1, N
        X = X - D0*DT
   10 CONTINUE
      VERLET = X
      END
"""

DRIVER = f"""
#include <stdio.h>
#include <stdint.h>
#include <string.h>
extern void accum_(int*, float*, float*);
extern double itermap_(int*, double*, double*, double*);
extern double verlet_(int*, double*, double*);
static uint64_t bits(double d){{ uint64_t u; memcpy(&u,&d,8); return u; }}
int main(void){{
    int n = {LOOPS};
    static float x[{LOOPS}];
    for (int i = 0; i < n; i++) x[i] = 1.0f/(float)(i+1);
    float s = 0.0f;
    accum_(&n, x, &s);
    double a = 0.9999, b = 0.5001, x0 = 0.3;
    double im = itermap_(&n, &a, &b, &x0);
    double d0 = 0.25, dt = 0.25;
    double v = verlet_(&n, &d0, &dt);
    printf("%016llx %016llx %016llx\\n",
           (unsigned long long)bits((double)s),
           (unsigned long long)bits(im),
           (unsigned long long)bits(v));
    printf("%.17g %.17g %.17g\\n", (double)s, im, v);
    return 0;
}}
"""

REF_FLAGS = ["-O1", "-ffp-contract=off", "-fno-tree-vectorize", "-mfpmath=sse",
             "-march=x86-64", "-std=legacy", "-fno-automatic"]
FMA_FLAGS = ["-O2", "-march=native", "-ffp-contract=fast", "-fno-tree-vectorize",
             "-std=legacy", "-fno-automatic"]


@unittest.skipIf(GCC is None or GFORTRAN is None, "gcc/gfortran required")
class TestHighLoopDrift(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = pathlib.Path(cls.tmp.name)
        (d / "drift.f").write_text(FORTRAN)
        (d / "driver.c").write_text(DRIVER)

        for tag, flags in (("ref", REF_FLAGS), ("fma", FMA_FLAGS)):
            r = cls._run([GFORTRAN, *flags, "-S", "drift.f", "-o", f"drift.{tag}.s"],
                         cwd=d)
            assert r.returncode == 0, r.stderr

        # sanity: the FMA build really did contract something
        fma_asm = (d / "drift.fma.s").read_text()
        assert "madd" in fma_asm, "compiler emitted no FMA; drift test is vacuous"

        # split the FMA build with the tool and check the gate passed
        res = normalize.normalize(fma_asm)
        assert res.verify is not None and res.verify.ok, \
            f"normalize gate failed: {res.verify.problems if res.verify else '?'}"
        (d / "drift.split.s").write_text(res.text)

        cls.outputs = {}
        for tag in ("ref", "fma", "split"):
            r = cls._run([GCC, "-c", f"drift.{tag}.s", "-o", f"drift.{tag}.o"], cwd=d)
            assert r.returncode == 0, r.stderr
            r = cls._run([GCC, "-o", f"run_{tag}", "driver.c", f"drift.{tag}.o"],
                         cwd=d)
            assert r.returncode == 0, r.stderr
            run = cls._run([f"./run_{tag}"], cwd=d)
            assert run.returncode == 0, run.stderr
            lines = run.stdout.strip().splitlines()
            cls.outputs[tag] = {
                "bits": lines[0].split(),
                "vals": [float(t) for t in lines[1].split()],
            }

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def _run(cmd, cwd=None):
        return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)

    # -- the guarantees -----------------------------------------------------

    def test_split_is_bit_identical_to_reference(self):
        """After normalization the 10,000-loop results must match exactly."""
        self.assertEqual(
            self.outputs["split"]["bits"], self.outputs["ref"]["bits"],
            "normalized build differs from the two-rounding reference:\n"
            f"  split={self.outputs['split']['bits']}\n"
            f"  ref  ={self.outputs['ref']['bits']}")

    def test_all_routines_match_bitwise(self):
        """Every routine, not just the aggregate, must agree bit for bit."""
        for idx, name in enumerate(("accum(single)", "itermap(fma-prone)",
                                    "verlet(no-fma)")):
            with self.subTest(routine=name):
                self.assertEqual(
                    self.outputs["split"]["bits"][idx],
                    self.outputs["ref"]["bits"][idx],
                    f"{name}: split {self.outputs['split']['bits'][idx]} != "
                    f"ref {self.outputs['ref']['bits'][idx]}")

    def test_fma_actually_diverges(self):
        """The test must not be vacuous: the FMA build has to differ somewhere."""
        self.assertNotEqual(self.outputs["fma"]["bits"], self.outputs["ref"]["bits"],
                            "FMA build matched the reference; nothing to fix -- "
                            "the drift test would be meaningless")

    def test_fma_drift_identified_in_the_expected_routine(self):
        """itermap (`x*a+b`) is the FMA-affected routine; verlet is not."""
        fma, ref = self.outputs["fma"]["bits"], self.outputs["ref"]["bits"]
        self.assertNotEqual(fma[1], ref[1], "itermap should diverge under FMA")
        self.assertEqual(fma[2], ref[2], "verlet has no FMA and must not diverge")

    def test_within_one_e_minus_six(self):
        """Stated tolerance: every routine agrees with the reference to 1e-6 rel."""
        ref = self.outputs["ref"]["vals"]
        for tag in ("fma", "split"):
            for idx, name in enumerate(("accum", "itermap", "verlet")):
                got, want = self.outputs[tag]["vals"][idx], ref[idx]
                with self.subTest(build=tag, routine=name):
                    if want == 0.0:
                        self.assertEqual(got, 0.0)
                    else:
                        rel = abs(got - want) / abs(want)
                        self.assertLessEqual(
                            rel, 1e-6,
                            f"{tag}/{name}: relative error {rel:.3e} exceeds 1e-6")

    def test_single_precision_accumulation_exact(self):
        """The single-precision sum is long but not FMA-prone: must be exact."""
        self.assertEqual(self.outputs["split"]["bits"][0],
                         self.outputs["ref"]["bits"][0])

    def test_loop_count_is_ten_thousand(self):
        self.assertEqual(LOOPS, 10000)


if __name__ == "__main__":
    unittest.main()