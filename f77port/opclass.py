"""Map assembly mnemonics to semantic operation classes.

The classes are the *rounding-relevant* operations.  Anything whose class is not
in :data:`FP_CLASSES` is ignored by the comparison tool.  This table is what makes
a SPARC listing and an x86 listing comparable at all.

Design rules
------------
* Every mnemonic maps to exactly one :class:`OpClass`.
* FP conditional branches are BRANCH, never FP arithmetic.
* Any 80-bit x87, fused-multiply-add, or packed/vector FP op is flagged as a
  variance source (the SPARC reference, built with ``-g -O`` and no ``-fast``,
  contains none of them).
"""

from __future__ import annotations

from enum import Enum


class OpClass(Enum):
    # rounding-relevant scalar FP arithmetic (must match the SPARC reference)
    FMUL = "fmul"
    FADD = "fadd"
    FSUB = "fsub"
    FDIV = "fdiv"
    FSQRT = "fsqrt"
    FCOM = "fcom"          # comparisons (FP-unit work)
    FCVT = "fcvt"          # int<->fp conversions (can round)
    FNEG = "fneg"          # sign ops (bit exact but FP-unit)
    FABS = "fabs"
    # variance sources: forbidden on a faithful x86 build
    FMA = "fma"
    X87 = "x87"            # 80-bit extended intermediates
    PACKED = "packed"      # VIS (SPARC) / SSE packed (x86)
    TRANSC_INLINE = "transc_inline"   # inline transcendental (x87 fsin/fcos)
    # library calls
    TRANSC_CALL = "transc_call"       # call exp/log/sin/...
    CALL = "call"
    # non-numeric
    MOVE = "move"
    INT = "int"
    BRANCH = "branch"
    OTHER = "other"


#: Classes that participate in the FP rounding fingerprint.
FP_CLASSES = frozenset([
    OpClass.FMUL, OpClass.FADD, OpClass.FSUB, OpClass.FDIV, OpClass.FSQRT,
    OpClass.FCOM, OpClass.FCVT, OpClass.FNEG, OpClass.FABS,
])

#: Classes that must never appear in a faithful x86 build.
VARIANCE_CLASSES = frozenset([
    OpClass.FMA, OpClass.X87, OpClass.PACKED, OpClass.TRANSC_INLINE,
])

# ---------------------------------------------------------------------------
# SPARC (Sun assembler syntax)
# ---------------------------------------------------------------------------

#: SPARC floating-point operations. FPop1 has both fsqrtd and fsmuld: the
#: earlier comment claiming "fsqrtd does not exist" was simply wrong, and its
#: absence made every double sqrt and every single*single->double multiply
#: classify as INT. Both are real, common instructions in F77 numeric code.
_SPARC_FP_OPS = {
    "fmuls": OpClass.FMUL, "fmuld": OpClass.FMUL, "fmulq": OpClass.FMUL,
    "fsmuld": OpClass.FMUL,          # single x single -> double
    "fadds": OpClass.FADD, "faddd": OpClass.FADD, "faddq": OpClass.FADD,
    "fsubs": OpClass.FSUB, "fsubd": OpClass.FSUB, "fsubq": OpClass.FSUB,
    "fdivs": OpClass.FDIV, "fdivd": OpClass.FDIV, "fdivq": OpClass.FDIV,
    "fsqrts": OpClass.FSQRT, "fsqrtd": OpClass.FSQRT, "fsqrtq": OpClass.FSQRT,
    "fcmps": OpClass.FCOM, "fcmpd": OpClass.FCOM, "fcmpq": OpClass.FCOM,
    "fcmpes": OpClass.FCOM, "fcmped": OpClass.FCOM, "fcmpeq": OpClass.FCOM,
    "fmovs": OpClass.MOVE, "fmovd": OpClass.MOVE, "fmovq": OpClass.MOVE,
    "fnegs": OpClass.FNEG, "fnegd": OpClass.FNEG, "fnegq": OpClass.FNEG,
    "fabss": OpClass.FABS, "fabsd": OpClass.FABS, "fabsq": OpClass.FABS,
    "fitos": OpClass.FCVT, "fitod": OpClass.FCVT, "fitoq": OpClass.FCVT,
    "fstoi": OpClass.FCVT, "fdtoi": OpClass.FCVT, "fqtoi": OpClass.FCVT,
    "fstod": OpClass.FCVT, "fdtos": OpClass.FCVT, "fqtos": OpClass.FCVT,
    "fstoq": OpClass.FCVT, "fdtoq": OpClass.FCVT, "fqtod": OpClass.FCVT,
}

#: VIS / packed (would be a variance source; the reference used no -xvector).
_SPARC_PACKED = {
    "fpadd16", "fpadd16s", "fpadd32", "fpadd32s", "fpsub16", "fpsub16s",
    "fpsub32", "fpsub32s", "fmul8x16", "fmul8x16al", "fmul8x16au",
    "fmul8sux16", "fmul8ulx16", "fmuld8sux16", "fmuld8ulx16",
    "fpack16", "fpack32", "fpackfix", "fpmerge", "faligndata",
}

_SPARC_BRANCH = {
    # Solaris ``dis`` prints an unconditional branch as ``b``; GNU as prefers
    # ``ba``. Both are the same instruction, and ``b`` has no other meaning in
    # SPARC, so it belongs here. Without it a dis listing's back-edge counted
    # as INT and every loop detector found nothing.
    "b", "ba", "bn", "be", "bne", "bg", "bge", "bl", "ble", "bgu", "bleu",
    "bneg", "bpos", "bcs", "bcc", "bvs", "bvc", "bz", "bgeu", "blu",
    "ret", "retl", "jmpl", "t", "ta", "sir",
}


def classify_sparc(mnemonic: str, operands: list[str]) -> OpClass:
    m = mnemonic.lower()
    base = m.split(",")[0]  # strip ",a" / ",pt" annul/predict suffixes

    if base in _SPARC_FP_OPS:
        return _SPARC_FP_OPS[base]
    if base in _SPARC_PACKED:
        return OpClass.PACKED
    # every f[b]xx is a floating-point conditional branch
    if base.startswith("fb") and base != "fb":
        return OpClass.BRANCH
    if base in _SPARC_BRANCH:
        return OpClass.BRANCH
    if m == "call":
        return _classify_call_target(operands)
    if m.startswith(("ld", "st")):
        return OpClass.MOVE
    return OpClass.INT


# ---------------------------------------------------------------------------
# x86-64 (AT&T syntax, as emitted by `gcc -S` / `gfortran -S`)
# ---------------------------------------------------------------------------

_X86_ARITH = {
    "add": OpClass.FADD, "sub": OpClass.FSUB, "mul": OpClass.FMUL,
    "div": OpClass.FDIV, "sqrt": OpClass.FSQRT,
    "min": OpClass.FCOM, "max": OpClass.FCOM,
    "ucomi": OpClass.FCOM, "comi": OpClass.FCOM,
}

#: Any of these implies 80-bit x87 intermediates -> variance source.
_X87 = {
    "fld", "fldl", "flds", "fldt", "fst", "fstp", "fstpl", "fstps", "fstpt",
    "fadd", "faddp", "faddl", "fadds", "fsub", "fsubp", "fsubr", "fsubrp",
    "fmul", "fmulp", "fmull", "fmuls", "fdiv", "fdivp", "fdivr", "fdivrp",
    "fsqrt", "fsin", "fcos", "fptan", "fpatan", "fyl2x", "f2xm1", "fscale",
    "fprem", "frndint", "fld1", "fldz", "fldpi", "fldl2e", "fldl2t",
    "fldlg2", "fldln2", "fchs", "fabs", "fxch", "fcom", "fcomp", "fucom",
    "fucomp", "fnstsw", "fldcw", "fnstcw", "fwait", "fstsw", "fstcw",
    "fildl", "filds", "fistpl", "fistps", "fildll", "fistpll",
}

_FMA = {
    "vfmadd132ss", "vfmadd132sd", "vfmadd213ss", "vfmadd213sd",
    "vfmadd231ss", "vfmadd231sd", "vfmadd132ps", "vfmadd132pd",
    "vfmadd213ps", "vfmadd213pd", "vfmadd231ps", "vfmadd231pd",
    "vfnmadd132ss", "vfnmadd132sd", "vfnmadd213ss", "vfnmadd213sd",
    "vfnmadd231ss", "vfnmadd231sd", "vfnmsub132ss", "vfnmsub132sd",
    "vfnmsub213ss", "vfnmsub213sd", "vfnmsub231ss", "vfnmsub231sd",
    "vfmsub132ss", "vfmsub132sd", "vfmsub213ss", "vfmsub213sd",
    "vfmsub231ss", "vfmsub231sd",
    # FMA4
    "vfmaddss", "vfmaddsd", "vfmaddps", "vfmaddpd",
    "vfnmaddss", "vfnmaddsd",
}

_TRANSC = {
    "exp", "expf", "exp2", "exp10", "expm1", "log", "logf", "log2", "log10",
    "log1p", "sin", "sinf", "cos", "cosf", "tan", "tanf", "asin", "acos",
    "atan", "atan2", "sinh", "cosh", "tanh", "asinh", "acosh", "atanh",
    "pow", "powf", "cbrt", "hypot", "erf", "erfc", "lgamma", "tgamma",
    "fmod", "remainder", "j0", "j1", "jn", "y0", "y1", "yn",
    "sinq", "cosq", "expq", "logq", "powq", "sqrtq",
}

_X86_BRANCH = {
    "jmp", "je", "jne", "jg", "jge", "jl", "jle", "ja", "jae", "jb", "jbe",
    "js", "jns", "jp", "jnp", "jz", "jnz", "ret", "retq", "leave", "loop",
    "jrcxz", "call", "callq",
}


def _classify_call_target(operands: list[str]) -> OpClass:
    if not operands:
        return OpClass.CALL
    target = operands[-1]
    name = target.split("@")[0].split("+")[0].strip().lstrip("*").strip()
    name = name.lower()
    stripped = name.lstrip("_").rstrip("_")
    base = stripped.split("_")[0] if "_" in stripped else stripped
    for cand in (name, stripped, base):
        if cand in _TRANSC:
            return OpClass.TRANSC_CALL
    return OpClass.CALL


def classify_x86(mnemonic: str, operands: list[str]) -> OpClass:
    m = mnemonic.lower()

    if m in _X87:
        if m in ("fsin", "fcos", "fptan", "fpatan"):
            return OpClass.TRANSC_INLINE
        return OpClass.X87
    if m in _FMA:
        return OpClass.FMA
    if m in ("call", "callq"):
        return _classify_call_target(operands)
    if m in _X86_BRANCH:
        return OpClass.BRANCH

    # Scalar / packed SSE mnemonics: [v]<base><ss|sd|ps|pd>.
    core = m[1:] if m.startswith("v") else m
    for base, cls in _X86_ARITH.items():
        for suf in ("ss", "sd", "ps", "pd"):
            if core == base + suf:
                if suf in ("ps", "pd"):
                    return OpClass.PACKED
                return cls
    # int<->fp conversions.  AT&T appends an operand-size suffix to the source
    # operand: q (64-bit), l (32-bit), w (16-bit).  gfortran emits the l form
    # whenever the value fits in %eax, which is most loops that convert a
    # loop counter -- so enumerate the stem, not every suffix combination.
    # Missing 'cvtsi2sdl' previously made x86 look like it had 0 fcvt against
    # SPARC's 1 fitod, which read as "different computation" in the report.
    if core in ("cvtsi2ss", "cvtsi2sd", "cvttss2si", "cvttsd2si",
                "cvtss2sd", "cvtsd2ss", "cvtss2si", "cvtsd2si"):
        return OpClass.FCVT
    if core.endswith(("q", "l", "w")) and core[:-1] in (
            "cvtsi2ss", "cvtsi2sd", "cvttss2si", "cvttsd2si"):
        return OpClass.FCVT
    if core.endswith(("pd", "ps")) and core.startswith("cvt"):
        return OpClass.PACKED

    # ABS and NEG have no dedicated x86 SSE instruction: gcc emits bit-masking
    # with SSE registers instead.  SPARC has real fabs*/fneg* instructions, so
    # classifying the x86 form as INT made the sides disagree on a pair of
    # operations that cannot affect rounding at all.
    #
    # The masks gcc uses live in .rodata and are *loaded*, not immediates
    # ("andps .LC0(%rip), %xmm0"), so the instruction line alone cannot tell
    # abs from an arbitrary bitwise and.  Operand-less classification is the
    # only sound option.  This is safe: gcc only emits SSE andps/xorps directly
    # on FP values for the sign-mask idioms, and any genuine SIMD loop has
    # already been caught by the PACKED branch above.
    #   ABS: andps/andpd with the sign bit cleared
    #   NEG: xorps/xorpd with the sign bit toggled
    if core in ("andps", "andpd"):
        return OpClass.FABS
    if core in ("xorps", "xorpd"):
        return OpClass.FNEG

    if m in ("movsd", "movss", "movapd", "movaps", "movdqa", "movdqu",
             "vmovsd", "vmovss", "vmovapd", "vmovaps", "vmovdqa", "vmovdqu"):
        return OpClass.MOVE

    if m.startswith(("push", "pop", "mov", "lea", "cmp", "test", "add", "sub",
                     "inc", "dec", "and", "or", "xor", "shl", "shr", "sar",
                     "imul", "idiv", "cdq", "cqo", "neg", "not", "set",
                     "stmxcsr", "ldmxcsr", "andl", "andq", "pxor",
                     "movq")):
        return OpClass.INT
    if m.startswith("nop"):
        return OpClass.OTHER
    return OpClass.OTHER


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def classify(dialect: str, mnemonic: str, operands: list[str]) -> OpClass:
    if dialect == "sparc":
        return classify_sparc(mnemonic, operands)
    if dialect == "x86":
        return classify_x86(mnemonic, operands)
    raise ValueError(f"unknown dialect {dialect!r}")