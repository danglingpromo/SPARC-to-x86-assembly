"""Operation classification and the two assembly rewrites.

``classify`` decides whether one mnemonic counts as rounding-relevant FP work;
everything downstream compares those counts. A wrong entry silently hides real
work, which is why most of this file is a table of mnemonic -> expected class.
"""

from __future__ import annotations

import re

import pytest

import f77port.normalize as N
from f77port import asmparse, normalize, opclass
from f77port.asmparse import SPARC, X86
from f77port.opclass import OpClass


def classify(dialect, mnemonic, operands=()):
    return opclass.classify(dialect, mnemonic, list(operands))


class TestClassifySparc:
    @pytest.mark.parametrize("mnemonic,expect", [
        ("fmuld", OpClass.FMUL), ("faddd", OpClass.FADD),
        ("fdivd", OpClass.FDIV), ("fsqrts", OpClass.FSQRT),
        ("fnegs", OpClass.FNEG), ("fabsd", OpClass.FABS),
    ])
    def test_fp_arithmetic(self, mnemonic, expect):
        assert classify(SPARC, mnemonic) is expect

    @pytest.mark.parametrize("mnemonic", ["fbne", "fba", "fbne,a"])
    def test_fp_branch_is_branch_not_arithmetic(self, mnemonic):
        """Every f[b]xx is a conditional branch, never FP arithmetic."""
        assert classify(SPARC, mnemonic) is OpClass.BRANCH

    @pytest.mark.parametrize("mnemonic,expect", [
        ("fsqrtd", OpClass.FSQRT), ("fsmuld", OpClass.FMUL),
        ("fdtoq", OpClass.FCVT),
    ])
    def test_previously_missing_table_entries(self, mnemonic, expect):
        """A wrong comment removed these entirely.

        "fsqrtd does not exist" was false: FPop1 has both. Their absence made
        every double SQRT and every single*single->double product classify as
        INT, hiding real FP work on the SPARC side.
        """
        assert classify(SPARC, mnemonic) is expect

    def test_vis_packed(self):
        assert classify(SPARC, "fpadd32") is OpClass.PACKED


class TestClassifyX86:
    @pytest.mark.parametrize("mnemonic,expect", [
        ("mulsd", OpClass.FMUL), ("addss", OpClass.FADD),
        ("sqrtsd", OpClass.FSQRT), ("mulpd", OpClass.PACKED),
        ("vaddps", OpClass.PACKED), ("fldt", OpClass.X87),
        ("fsin", OpClass.TRANSC_INLINE), ("vfmadd231sd", OpClass.FMA),
    ])
    def test_scalar_and_variance(self, mnemonic, expect):
        assert classify(X86, mnemonic) is expect

    @pytest.mark.parametrize("target,expect", [
        ("exp@PLT", OpClass.TRANSC_CALL),
        ("printf@PLT", OpClass.CALL),
    ])
    def test_call_targets(self, target, expect):
        assert classify(X86, "call", [target]) is expect

    @pytest.mark.parametrize("mnemonic,expect", [
        ("andps", OpClass.FABS), ("andpd", OpClass.FABS),
        ("xorps", OpClass.FNEG), ("xorpd", OpClass.FNEG),
        ("pxor", OpClass.INT),
    ])
    def test_abs_neg_mask_symmetry(self, mnemonic, expect):
        """ABS/NEG must land in the same class on both machines.

        SPARC has real fabs*/fneg* instructions. x86 SSE does not: gcc masks
        the sign bit with andps/xorps against a .rodata constant. Classifying
        the x86 form as INT made every ABS in the source show up as a one-sided
        'only=fabs' failure. pxor is the zero idiom and must stay INT.
        """
        operands = ["%xmm0", "%xmm0"] if mnemonic == "pxor" \
            else [".LC0(%rip)", "%xmm0"]
        assert classify(X86, mnemonic, operands) is expect

    @pytest.mark.parametrize("cls", [OpClass.FABS, OpClass.FNEG])
    def test_abs_neg_are_counted_fp_not_variance(self, cls):
        assert cls in opclass.FP_CLASSES
        assert cls not in opclass.VARIANCE_CLASSES


class TestFmaExpansion:
    @pytest.mark.parametrize("mnemonic,expect_in", [
        ("vfmadd213sd", ["mulsd\t%xmm0, %xmm2", "addsd\t%xmm1, %xmm2"]),
        # 231 needs a scratch register because the addend is the destination
        ("vfmadd231sd", ["movapd\t%xmm0, %xmm15"]),
    ])
    def test_expansion(self, mnemonic, expect_in):
        text = f"\tf:\n\t{mnemonic}\t%xmm0, %xmm1, %xmm2\n"
        res = normalize.normalize(text, add_guard=False, check=False)
        for needle in expect_in:
            assert needle in res.text
        assert "vfmadd" not in res.text

    def test_negative_fma_is_unsupported(self):
        res = normalize.normalize("\tf:\n\tvfnmadd231sd\t%xmm0, %xmm1, %xmm2\n",
                                  add_guard=False, check=False)
        assert res.unsupported is not None

    def test_expansion_removes_the_fixture_leak(self, fixtures_dir):
        res = normalize.normalize((fixtures_dir / "leaky.x86.s").read_text(),
                                  add_guard=False, check=False)
        assert "vfmadd" not in res.text


@pytest.fixture
def guarded(fixtures_dir):
    return normalize.normalize((fixtures_dir / "sample.x86.s").read_text(),
                               expand_fmas=False)


@pytest.fixture
def leaky(fixtures_dir):
    src = (fixtures_dir / "leaky.x86.s").read_text()
    return src, normalize.normalize(src, expand_fmas=True)


class TestGuard:
    def test_inserted_in_framed_function(self, guarded):
        assert guarded.guard is not None
        assert guarded.guard.guards_inserted == 1
        assert "stmxcsr\t" in guarded.text
        assert "ldmxcsr\t" in guarded.text
        assert re.search(r"stmxcsr\t-\d+\(%rbp\)", guarded.text)
        assert re.search(r"ldmxcsr\t-\d+\(%rbp\)", guarded.text)

    def test_slots_below_compiler_locals(self, guarded):
        """Guard slots must not overlap the compiler's local offsets."""
        # the fixture's deepest local is -32(%rbp)
        save_off = int(re.search(r"stmxcsr\t-(\d+)\(%rbp\)",
                                 guarded.text).group(1))
        assert save_off >= 32 + 12, "guard slot overlaps compiler locals"

    def test_restore_before_frame_teardown(self, guarded):
        """MXCSR must be restored while %rbp still points at our frame."""
        lines = [l.strip() for l in guarded.text.splitlines()]
        idx = next(i for i, l in enumerate(lines)
                   if l.startswith(("popq\t%rbp", "pop\t%rbp")))
        assert "ldmxcsr" in " ".join(lines[max(0, idx - 3):idx])

    def test_stack_adjustment_is_balanced(self, guarded):
        assert (guarded.text.count("subq\t$16, %rsp")
                == guarded.text.count("addq\t$16, %rsp"))

    def test_mask_clears_ftz_daz_and_rounding(self, guarded):
        """~0xE040 as a signed 32-bit immediate == -57409."""
        assert "andl\t$-57409, %eax" in guarded.text
        # must NOT set FTZ/DAZ (the old bug)
        assert "orl\t$0x8040, %eax" not in guarded.text

    def test_mask_arithmetic(self):
        mask = int(N.MXCSR_CLEAR_MASK) & 0xFFFFFFFF
        assert mask == 0xFFFF1FBF
        assert mask & 0x8000 == 0            # FTZ cleared
        assert mask & 0x0040 == 0            # DAZ cleared
        assert mask & 0x6000 == 0            # rounding cleared
        assert mask & 0x1F80 == 0x1F80       # exception masks untouched


class TestIdempotence:
    def test_second_pass_changes_nothing(self, fixtures_dir):
        """Re-normalizing must not stack a second MXCSR guard.

        Callers reasonably run normalize over their own output; nesting a
        second stmxcsr/ldmxcsr pair and a second 16-byte reservation still
        passed the old verify gate, which only checked presence.
        """
        src = (fixtures_dir / "sample.x86.s").read_text()
        once = normalize.normalize(src, expand_fmas=False)
        twice = normalize.normalize(once.text, expand_fmas=False)
        assert once.text == twice.text, "second pass changed the listing"
        assert twice.text.count("stmxcsr") == 1, "guard duplicated"
        assert any("already guarded" in n for n in twice.notes)

    def test_unguarded_input_still_gets_a_guard(self, fixtures_dir):
        src = (fixtures_dir / "sample.x86.s").read_text()
        assert "stmxcsr" not in src
        assert "stmxcsr" in normalize.normalize(src, expand_fmas=False).text


class TestVerifyGate:
    def test_clean_input_passes(self, fixtures_dir):
        res = normalize.normalize(
            (fixtures_dir / "sample.x86.s").read_text())
        assert res.verify is not None
        assert res.verify.ok, res.verify.problems

    def test_leaky_input_cannot_pass(self, leaky):
        """x87 ops cannot be removed, so the gate must refuse."""
        src, res = leaky
        assert res.verify is not None and not res.verify.ok
        assert res.text == src, "refused output must be the original text"


class TestShims:
    def test_redirects_sun_libm_only(self):
        from f77port.normalize import redirect_shims
        lines = asmparse.parse("\tcall\texp@PLT\n\tcall\tprintf@PLT\n", X86)
        res = redirect_shims(lines)
        text = "\n".join(res.text)
        assert "call\t__f77port_exp" in text
        assert "call\tprintf@PLT" in text
        assert res.rewritten == {"exp": 1}


class TestIntensityLevels:
    """Normalization intensity, in the spirit of -O levels.

    Each step applies more transformations and carries more risk. 'safe' is
    purely mechanical: split FMAs and insert the guard, neither of which
    guesses. 'aggressive' also redirects libm calls to the Sun-compatible
    shims, which changes which implementation computes a transcendental.
    """

    def test_safe_is_the_default(self):
        r = normalize.normalize("\tmovss\t(%rdi), %xmm0\n\tret\n")
        assert r.level == "safe"
        assert r.shims is None

    def test_aggressive_enables_shims(self):
        r = normalize.normalize("\tmovss\t(%rdi), %xmm0\n\tret\n",
                                level="aggressive")
        assert r.level == "aggressive"
        assert r.shims is not None

    def test_aggressive_redirects_a_libm_call(self):
        src = "\tcall\tsin\n\tret\n"
        safe = normalize.normalize(src, level="safe")
        aggr = normalize.normalize(src, level="aggressive")
        assert "call\tsin" in safe.text
        assert "__f77port_sin" in aggr.text
        assert aggr.shims.rewritten == {"sin": 1}

    def test_unknown_level_is_an_error(self):
        with pytest.raises(ValueError, match="unknown intensity"):
            normalize.normalize("\tret\n", level="turbo")

    def test_options_for_returns_a_copy(self):
        opts = normalize.options_for("safe")
        opts["shim_calls"] = True
        assert normalize.options_for("safe")["shim_calls"] is False
