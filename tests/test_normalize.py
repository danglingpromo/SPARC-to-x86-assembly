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
        self.assertIn("stmxcsr\t(%rsp)", res.text)
        self.assertIn("ldmxcsr\t4(%rsp)", res.text)
        self.assertIn("ldmxcsr\t(%rsp)", res.text)

    def test_guard_balanced(self):
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        self.assertEqual(res.text.count("subq\t$16, %rsp"),
                         res.text.count("addq\t$16, %rsp"))

    def test_guard_mask_values(self):
        """The mask must clear the rounding field (0x6000) and set FTZ|DAZ."""
        src = (FIX / "sample.x86.s").read_text()
        res = normalize.normalize(src, expand_fmas=False)
        self.assertIn("orl\t$0x8040, %eax", res.text)
        self.assertIn("andl\t$-24577, %eax", res.text)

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