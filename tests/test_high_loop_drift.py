"""Does a 10,000-iteration float loop stay consistent to 1e-6 after normalizing?

Long loops are where ulp differences compound into visible drift, so the same
Fortran source is compiled three ways:

    ref    -O1 -ffp-contract=off -fno-tree-vectorize -mfpmath=sse
           one rounding per operation, no FMA: what the SPARC side does
    fma    -O2 -march=native -ffp-contract=fast
    split  the fma assembly after f77port normalize

Three things are asserted. First, split == ref bit for bit on every routine --
stronger than the 1e-6 tolerance and the whole point of the tool. Second,
fma != ref somewhere, so the test is not vacuous. Third, whatever does diverge
stays within 1e-6 relative.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

from f77port import normalize

GCC = shutil.which("gcc")
GFORTRAN = shutil.which("gfortran")
pytestmark = pytest.mark.skipif(GCC is None or GFORTRAN is None,
                                reason="gcc/gfortran required")

LOOPS = 10000

FORTRAN = """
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
C     x <- x*a + b : multiplies then adds, contracts to FMA, compounds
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

DRIVER = """
#include <stdio.h>
#include <stdint.h>
#include <string.h>
extern void accum_(int*, float*, float*);
extern double itermap_(int*, double*, double*, double*);
extern double verlet_(int*, double*, double*);
static uint64_t bits(double d){ uint64_t u; memcpy(&u,&d,8); return u; }
int main(void){
    int n = %d;
    static float x[%d];
    for (int i = 0; i < n; i++) x[i] = 1.0f/(float)(i+1);
    float s = 0.0f;
    accum_(&n, x, &s);
    double a = 0.9999, b = 0.5001, x0 = 0.3;
    double im = itermap_(&n, &a, &b, &x0);
    double d0 = 0.25, dt = 0.25;
    double v = verlet_(&n, &d0, &dt);
    printf("%%016llx %%016llx %%016llx\\n",
           (unsigned long long)bits((double)s),
           (unsigned long long)bits(im),
           (unsigned long long)bits(v));
    printf("%%.17g %%.17g %%.17g\\n", (double)s, im, v);
    return 0;
}
""" % (LOOPS, LOOPS)

REF_FLAGS = ["-O1", "-ffp-contract=off", "-fno-tree-vectorize", "-mfpmath=sse",
             "-march=x86-64", "-std=legacy", "-fno-automatic"]
FMA_FLAGS = ["-O2", "-march=native", "-ffp-contract=fast",
             "-fno-tree-vectorize", "-std=legacy", "-fno-automatic"]
ROUTINES = ("accum(single)", "itermap(fma-prone)", "verlet(no-fma)")


def run(cmd, cwd):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def build(tag, flags, d):
    r = run([GFORTRAN, *flags, "-S", "drift.f", "-o", f"drift.{tag}.s"], d)
    assert r.returncode == 0, r.stderr


def compile_and_run(tag, d):
    for cmd in ([GCC, "-c", f"drift.{tag}.s", "-o", f"drift.{tag}.o"],
                [GCC, "-o", f"run_{tag}", "driver.c", f"drift.{tag}.o"],
                [f"./run_{tag}"]):
        r = run(cmd, d)
        assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    return {"bits": lines[0].split(),
            "vals": [float(t) for t in lines[1].split()]}


@pytest.fixture(scope="module")
def outputs(tmp_path_factory):
    d = tmp_path_factory.mktemp("drift")
    (d / "drift.f").write_text(FORTRAN)
    (d / "driver.c").write_text(DRIVER)

    build("ref", REF_FLAGS, d)
    build("fma", FMA_FLAGS, d)

    fma_asm = (d / "drift.fma.s").read_text()
    assert "madd" in fma_asm, "compiler emitted no FMA; the test would be vacuous"

    res = normalize.normalize(fma_asm)
    assert res.verify is not None and res.verify.ok, (
        f"normalize gate failed: "
        f"{res.verify.problems if res.verify else '?'}")
    (d / "drift.split.s").write_text(res.text)

    return {tag: compile_and_run(tag, d) for tag in ("ref", "fma", "split")}


def test_split_is_bit_identical_to_reference(outputs):
    """The strongest form of the guarantee: after a 10,000-iteration loop the
    normalized build is indistinguishable from the two-rounding reference."""
    assert outputs["split"]["bits"] == outputs["ref"]["bits"], (
        f"split={outputs['split']['bits']}\nref  ={outputs['ref']['bits']}")


@pytest.mark.parametrize("idx,name", list(enumerate(ROUTINES)))
def test_each_routine_matches_bitwise(outputs, idx, name):
    assert outputs["split"]["bits"][idx] == outputs["ref"]["bits"][idx], name


def test_fma_actually_diverges(outputs):
    """Without this the drift test proves nothing about the tool."""
    assert outputs["fma"]["bits"] != outputs["ref"]["bits"], (
        "the FMA build matched the reference, so there was nothing to fix")


def test_divergence_is_confined_to_the_fma_routine(outputs):
    """itermap (x*a+b) contracts; verlet (x - d*dt) has nothing to contract."""
    fma, ref = outputs["fma"]["bits"], outputs["ref"]["bits"]
    assert fma[1] != ref[1], "itermap should diverge under FMA"
    assert fma[2] == ref[2], "verlet has no FMA and must not diverge"


@pytest.mark.parametrize("tag", ["fma", "split"])
@pytest.mark.parametrize("idx,name", list(enumerate(("accum", "itermap",
                                                     "verlet"))))
def test_within_the_stated_tolerance(outputs, tag, idx, name):
    want = outputs["ref"]["vals"][idx]
    got = outputs[tag]["vals"][idx]
    if want == 0.0:
        assert got == 0.0
    else:
        assert abs(got - want) / abs(want) <= 1e-6


def test_single_precision_sum_is_exact(outputs):
    """Long, but not FMA-prone: the split must reproduce it exactly."""
    assert outputs["split"]["bits"][0] == outputs["ref"]["bits"][0]