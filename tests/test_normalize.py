import pathlib
import unittest

from f77port import asmparse
from f77port.asmparse import SPARC, X86
from f77port import normalize, opclass
from f77port.opclass import OpClass

FIX = pathlib.Path(__file__).parent / "fixtures"


def _has(text: str, needle: str) -> bool:
    return needle in text


class TestOpClass(unittest.TestCase):
    def test_sparc_fp_ops(self):
        self.assertIs(opclass.classify(SPARC, "fmuld", []), OpClass.FMUL)
        self.assertIs(opclass.classify(SPARC, "faddd", []), OpClass.FADD)
        self.assertIs(opclass.classify(SPARC, "fdivd", []), OpClass.FDIV)
        self.assertIs(opclass.classify(SPARC, "fsqrts", []), OpClass.FSQRT)

    def test_sparc_fp_branch_is_branch_not_fp(self):
        """fbne must classify as BRANCH, never as an FP arithmetic op."""
        self.assertIs(opclass.classify(SPARC, "fbne", []), OpClass.BRANCH)
        self.assertIs(opclass.classify(SPARC, "fba", []), OpClass.BRANCH)
        self.assertIs(opclass.classify(SPARC, "fbne,a", []), OpClass.BRANCH)

    def test_sparc_vis_packed(self):
        self.assertIs(opclass.classify(SPARC, "fpadd32", []), OpClass.PACKED)

    def test_x86_scalar(self):
        self.assertIs(opclass.classify(X86, "mulsd", []), OpClass.FMUL)
        self.assertIs(opclass.classify(X86, "addss", []), OpClass.FADD)
        self.assertIs(opclass.classify(X86, "sqrtsd", []), OpClass.FSQRT)

    def test_x86_packed_detected(self):
        self.assertIs(opclass.classify(X86, "mulpd", []), OpClass.PACKED)
        self.assertIs(opclass.classify(X86, "vaddps", []), OpClass.PACKED)

    def test_x87_detected(self):
        self.assertIs(opclass.classify(X86, "fldt", []), OpClass.X87)
        self.assertIs(opclass.classify(X86, "fsin", []), OpClass.TRANSC_INLINE)

    def test_fma_detected(self):
        self.assertIs(opclass.classify(X86, "vfmadd231sd", []), OpClass.FMA)

    def test_transcendental_call(self):
        self.assertIs(opclass.classify(X86, "call", ["exp@PLT"]), OpClass.TRANSC_CALL)
        self.assertIs(opclass.classify(X86, "call", ["printf@PLT"]), OpClass.CALL)

    def test_x86_abs_neg_mask_symmetry(self):
        """ABS/NEG must land in the same class on both machines.

        SPARC has real fabs*/fneg* instructions. x86 SSE does not: gcc masks
        the sign bit with andps/xorps against a .rodata constant. Classifying
        the x86 form as INT made every ABS in the source show up as a
        one-sided 'only=fabs' failure. The masks are loaded, not immediate,
        so the mnemonic is the only usable signal.
        """
        self.assertIs(opclass.classify(X86, "andps", ["%xmm1", "%xmm0"]),
                      OpClass.FABS)
        self.assertIs(opclass.classify(X86, "andpd", [".LC0(%rip)", "%xmm0"]),
                      OpClass.FABS)
        self.assertIs(opclass.classify(X86, "xorps", ["%xmm1", "%xmm0"]),
                      OpClass.FNEG)
        self.assertIs(opclass.classify(X86, "xorpd", [".LC0(%rip)", "%xmm0"]),
                      OpClass.FNEG)

    def test_abs_neg_classes_are_counted(self):
        """Both sides must agree these are rounding-irrelevant but FP."""
        for cls in (OpClass.FABS, OpClass.FNEG):
            self.assertIn(cls, opclass.FP_CLASSES)
            self.assertNotIn(cls, opclass.VARIANCE_CLASSES)

    def test_pxor_zeroing_is_not_abs(self):
        """pxor is the canonical zero idiom and must stay out of the FP count."""
        self.assertIs(opclass.classify(X86, "pxor", ["%xmm0", "%xmm0"]),
                      OpClass.INT)

    def test_sparc_fsqrtd_and_fsmuld_are_fp(self):
        """A wrong comment once removed these from the table entirely.

        'fsqrtd does not exist' was false: FPop1 has both. Their absence made
        every double SQRT and every single*single->double product classify as
        INT, hiding real FP work on the SPARC side.
        """
        self.assertIs(opclass.classify(SPARC, "fsqrtd", []), OpClass.FSQRT)
        self.assertIs(opclass.classify(SPARC, "fsmuld", []), OpClass.FMUL)
        self.assertIs(opclass.classify(SPARC, "fdtoq", []), OpClass.FCVT)


class TestFmaExpansion(unittest.TestCase):
    def test_213_expansion(self):
        text = "\tf:\n\tvfmadd213sd\t%xmm0, %xmm1, %xmm2\n"
        res = normalize.normalize(text, add_guard=False, check=False)
        self.assertIn("mulsd\t%xmm0, %xmm2", res.text)
        self.assertIn("addsd\t%xmm1, %xmm2", res.text)
        self.assertNotIn("vfmadd", res.text)

    def test_231_expansion_uses_scratch(self):
        text = "\tf:\n\tvfmadd231sd\t%xmm0, %xmm1, %xmm2\n"
        res = normalize.normalize(text, add_guard=False, check=False)
        self.assertIn("movapd\t%xmm0, %xmm15", res.text)
        self.assertNotIn("vfmadd", res.text)

    def test_negative_fma_raises_unsupported(self):
        text = "\tf:\n\tvfnmadd231sd\t%xmm0, %xmm1, %xmm2\n"
        res = normalize.normalize(text, add_guard=False, check=False)
        self.assertIsNotNone(res.unsupported)

    def test_expansion_removes_fma_leak(self):
        src = (FIX / "leaky.x86.s").read_text()
        res = normalize.normalize(src, add_guard=False, check=False)
        self.assertNotIn("vfmadd", res.text)


class TestGuard(unittest.TestCase):
    def test_guard_inserted_in_framed_function(self):
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        self.assertIsNotNone(res.guard)
        self.assertEqual(res.guard.guards_inserted, 1)
        self.assertIn("stmxcsr\t", res.text)
        self.assertIn("ldmxcsr\t", res.text)
        # slots must be frame-relative, below the compiler's own locals
        self.assertRegex(res.text, r"stmxcsr\t-\d+\(%rbp\)")
        self.assertRegex(res.text, r"ldmxcsr\t-\d+\(%rbp\)")

    def test_guard_slots_below_compiler_locals(self):
        """Guard slots must not overlap the compiler's local offsets."""
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        import re
        # the fixture's deepest local is -32(%rbp); guard slots must be below it
        save_off = int(re.search(r"stmxcsr\t-(\d+)\(%rbp\)", res.text).group(1))
        self.assertGreaterEqual(save_off, 32 + 12,
                                "guard slot overlaps compiler locals")

    def test_guard_restore_before_leave(self):
        """MXCSR must be restored while %rbp still points at our frame."""
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        lines = [l.strip() for l in res.text.splitlines()]
        # find the popq %rbp epilogue (this fixture uses popq, not leave)
        idx = next(i for i, l in enumerate(lines) if l.startswith("popq\t%rbp")
                   or l.startswith("pop\t%rbp"))
        window = " ".join(lines[max(0, idx - 3):idx])
        self.assertIn("ldmxcsr", window)

    def test_guard_balanced(self):
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        self.assertEqual(res.text.count("subq\t$16, %rsp"),
                         res.text.count("addq\t$16, %rsp"))

    def test_guard_mask_values(self):
        """The guard must clear FTZ (bit 15), DAZ (bit 6) and rounding (13-14)."""
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        # ~0xE040 as a signed 32-bit immediate == -57409
        self.assertIn("andl\t$-57409, %eax", res.text)
        # must NOT set FTZ/DAZ (the old bug)
        self.assertNotIn("orl\t$0x8040, %eax", res.text)

    def test_normalize_is_idempotent(self):
        """Re-normalizing must not stack a second MXCSR guard.

        Callers reasonably run normalize over their own output; nesting a
        second stmxcsr/ldmxcsr pair and a second 16-byte frame reservation
        still passed the old verify gate, which only checked presence.
        """
        src = (FIX / "sample.x86.s").read_text()
        once = normalize.normalize(src, expand_fmas=False)
        twice = normalize.normalize(once.text, expand_fmas=False)
        self.assertEqual(once.text, twice.text,
                         "second pass changed the listing")
        self.assertEqual(twice.text.count("stmxcsr"), 1,
                         "guard duplicated on second pass")
        self.assertTrue(any("already guarded" in n for n in twice.notes),
                        f"no idempotency note: {twice.notes}")

    def test_unguarded_input_still_gets_a_guard(self):
        """The idempotency check must not skip genuinely unguarded input."""
        src = (FIX / "sample.x86.s").read_text()
        self.assertNotIn("stmxcsr", src)
        res = normalize.normalize(src, expand_fmas=False)
        self.assertIn("stmxcsr", res.text)

    def test_guard_mask_arithmetic(self):
        """Verify the mask constant really clears the right bits."""
        import f77port.normalize as N
        mask = int(N.MXCSR_CLEAR_MASK) & 0xFFFFFFFF
        self.assertEqual(mask, 0xFFFF1FBF)          # ~0xE040
        self.assertEqual(mask & 0x8000, 0)          # FTZ cleared
        self.assertEqual(mask & 0x0040, 0)          # DAZ cleared
        self.assertEqual(mask & 0x6000, 0)          # rounding cleared
        self.assertEqual(mask & 0x1F80, 0x1F80)     # exception masks untouched

    def test_full_normalize_passes_gate(self):
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src)
        self.assertIsNotNone(res.verify)
        self.assertTrue(res.verify.ok, res.verify.problems)

    def test_leaky_normalize_cannot_pass_gate(self):
        """x87 ops cannot be removed, so the gate must refuse (text unchanged)."""
        src = (FIX / "leaky.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=True)
        self.assertTrue(res.verify is not None and not res.verify.ok)
        self.assertEqual(res.verify.text if hasattr(res.verify, "text") else src, src)


class TestShims(unittest.TestCase):
    def test_shim_redirect(self):
        from f77port.normalize import redirect_shims
        lines = asmparse.parse("\tcall\texp@PLT\n\tcall\tprintf@PLT\n", X86)
        res = redirect_shims(lines)
        text = "\n".join(res.text)
        self.assertIn("call\t__f77port_exp", text)
        self.assertIn("call\tprintf@PLT", text)
        self.assertEqual(res.rewritten, {"exp": 1})


if __name__ == "__main__":
    unittest.main()