"""Does a long float loop stay consistent to 1e-6 after normalizing?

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

The sources live in ``tests/fixtures``; the loop count is a parameter, so the
same test covers a short loop and a long one without a second copy of the
Fortran.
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

#: The sample sources. Read from disk, never embedded: a Fortran program in a
#: Python string is a test input that cannot be compiled or inspected on its
#: own, and it drifts from the real thing.
FIXTURES = pathlib.Path(__file__).parent / "fixtures"

#: Loop counts to check. 10000 is where drift compounds; 1 is the control that
#: proves the harness itself is not the source of a difference.
LOOPS = (1, 10000)

#: Routine order in the driver's output, and what each one is for.
ROUTINES = ("accum(single)", "itermap(fma-prone)", "verlet(no-fma)")

REF_FLAGS = ["-O1", "-ffp-contract=off", "-fno-tree-vectorize", "-mfpmath=sse",
             "-march=x86-64", "-std=legacy", "-fno-automatic"]
FMA_FLAGS = ["-O2", "-march=native", "-ffp-contract=fast",
             "-fno-tree-vectorize", "-std=legacy", "-fno-automatic"]


def run(cmd, cwd):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def build(tag, flags, d):
    r = run([GFORTRAN, *flags, "-S", "drift.f", "-o", f"drift.{tag}.s"], d)
    assert r.returncode == 0, r.stderr


def compile_and_run(tag, loops, d):
    for cmd in ([GCC, "-c", f"drift.{tag}.s", "-o", f"drift.{tag}.o"],
                [GCC, "-o", f"run_{tag}", "drift_driver.c", f"drift.{tag}.o"],
                [f"./run_{tag}", str(loops)]):
        r = run(cmd, d)
        assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    return {"bits": lines[0].split(),
            "vals": [float(t) for t in lines[1].split()]}


@pytest.fixture(scope="module")
def assembly(tmp_path_factory):
    """The three assembly files, built once for the whole module."""
    d = tmp_path_factory.mktemp("drift")
    shutil.copy(FIXTURES / "drift.f", d / "drift.f")
    shutil.copy(FIXTURES / "drift_driver.c", d / "drift_driver.c")

    build("ref", REF_FLAGS, d)
    build("fma", FMA_FLAGS, d)

    fma_asm = (d / "drift.fma.s").read_text()
    assert "madd" in fma_asm, "compiler emitted no FMA; the test would be vacuous"

    res = normalize.normalize(fma_asm)
    assert res.verify is not None and res.verify.ok, (
        f"normalize gate failed: "
        f"{res.verify.problems if res.verify else '?'}")
    (d / "drift.split.s").write_text(res.text)
    return d


@pytest.fixture(scope="module")
def outputs(assembly):
    """Run each build at each loop count: ``outputs[loops][tag]``."""
    return {n: {tag: compile_and_run(tag, n, assembly)
                for tag in ("ref", "fma", "split")}
            for n in LOOPS}


@pytest.mark.parametrize("loops", LOOPS)
def test_split_is_bit_identical_to_reference(outputs, loops):
    """The strongest form of the guarantee: after a long loop the normalized
    build is indistinguishable from the two-rounding reference."""
    got, want = outputs[loops]["split"]["bits"], outputs[loops]["ref"]["bits"]
    assert got == want, f"split={got}\nref  ={want}"


@pytest.mark.parametrize("loops", LOOPS)
@pytest.mark.parametrize("idx,name", list(enumerate(ROUTINES)))
def test_each_routine_matches_bitwise(outputs, loops, idx, name):
    assert outputs[loops]["split"]["bits"][idx] == \
        outputs[loops]["ref"]["bits"][idx], name


@pytest.mark.parametrize("loops", LOOPS)
def test_fma_actually_diverges(outputs, loops):
    """Without this the drift test proves nothing about the tool."""
    assert outputs[loops]["fma"]["bits"] != outputs[loops]["ref"]["bits"], (
        "the FMA build matched the reference, so there was nothing to fix")


@pytest.mark.parametrize("loops", LOOPS)
def test_divergence_is_confined_to_the_fma_routine(outputs, loops):
    """itermap (x*a+b) contracts; verlet (x - d*dt) has nothing to contract."""
    fma, ref = outputs[loops]["fma"]["bits"], outputs[loops]["ref"]["bits"]
    assert fma[1] != ref[1], "itermap should diverge under FMA"
    assert fma[2] == ref[2], "verlet has no FMA and must not diverge"


@pytest.mark.parametrize("loops", LOOPS)
@pytest.mark.parametrize("tag", ["fma", "split"])
@pytest.mark.parametrize("idx,name", list(enumerate(("accum", "itermap",
                                                     "verlet"))))
def test_within_the_stated_tolerance(outputs, loops, tag, idx, name):
    want = outputs[loops]["ref"]["vals"][idx]
    got = outputs[loops][tag]["vals"][idx]
    if want == 0.0:
        assert got == 0.0
    else:
        assert abs(got - want) / abs(want) <= 1e-6


@pytest.mark.parametrize("loops", LOOPS)
def test_single_precision_sum_is_exact(outputs, loops):
    """Long, but not FMA-prone: the split must reproduce it exactly."""
    assert outputs[loops]["split"]["bits"][0] == \
        outputs[loops]["ref"]["bits"][0]
