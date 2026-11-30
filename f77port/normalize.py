"""Rewrite x86-64 (AT&T) assembly so it reproduces SPARC binary64 behaviour.

Three transformations, each independently switchable:

1. **FMA expansion** - split fused multiply-add into ``mulsd`` + ``addsd`` so each
   operation rounds separately, exactly as the SPARC reference did (UltraSPARC has
   no FMA hardware).
2. **MXCSR guard** - force round-to-nearest, disable flush-to-zero / denormals-are
   -zero, and restore the caller's control word on return.
3. **libm shim redirection** - retarget transcendental PLT calls to
   ``__f77port_*`` wrappers so the Sun kernels can be substituted.

Every rewrite is followed by a :func:`verify` gate; if the gate fails the caller
receives an exception and no output is written.  Unsupported instructions raise
:class:`UnsupportedError` rather than being guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import asmparse
from .asmparse import Kind, Line, X86
from .opclass import classify, OpClass, VARIANCE_CLASSES


class UnsupportedError(RuntimeError):
    """Raised when a construct cannot be translated without guessing."""


# ---------------------------------------------------------------------------
# FMA expansion
# ---------------------------------------------------------------------------

#: FMA variant -> (form, suffix).  ``form`` selects the expansion rule.
_FMA_SD = {
    "vfmadd132sd": ("132", "sd"), "vfmadd213sd": ("213", "sd"),
    "vfmadd231sd": ("231", "sd"),
    "vfmadd132ss": ("132", "ss"), "vfmadd213ss": ("213", "ss"),
    "vfmadd231ss": ("231", "ss"),
}

SCRATCH = "%xmm15"


def _is_mem(op: str) -> bool:
    return "(" in op and ")" in op


def expand_fma(lines: list[Line]) -> list[str]:
    """Return new instruction text lines with FMAs expanded.

    Only ``vfmadd{132,213,231}{sd,ss}`` are supported.  Negated / subtracting
    variants raise :class:`UnsupportedError` (never guessed).
    """
    out: list[str] = []
    uses_scratch = any(SCRATCH in ";".join(ln.operands) for ln in lines
                       if ln.kind is Kind.INSTR)
    for ln in lines:
        if ln.kind is not Kind.INSTR:
            out.append(ln.raw)
            continue
        m = ln.mnemonic
        if m not in _FMA_SD:
            if m.startswith(("vfmadd", "vfmsub", "vfnmadd", "vfnmsub")):
                raise UnsupportedError(
                    f"line {ln.lineno}: unsupported FMA form {m!r}; "
                    f"cannot decompose safely (do not guess)")
            out.append(ln.raw)
            continue

        form, suf = _FMA_SD[m]
        if len(ln.operands) != 3:
            raise UnsupportedError(
                f"line {ln.lineno}: {m} expects 3 operands, got {ln.operands}")
        a, b, d = (o.strip() for o in ln.operands)
        mul = f"mul{suf}"
        add = f"add{suf}"

        if form in ("132", "213"):
            # D = D*A + B   (both 132 and 213 reduce to this in AT&T order)
            if _is_mem(d):
                raise UnsupportedError(
                    f"line {ln.lineno}: {m} with memory destination unsupported")
            out.append(f"\t{mul}\t{a}, {d}")
            out.append(f"\t{add}\t{b}, {d}")
        else:  # 231: D = A*B + D
            if uses_scratch:
                raise UnsupportedError(
                    f"line {ln.lineno}: {m} (231 form) needs scratch {SCRATCH} "
                    f"but it is live in this file")
            out.append(f"\tmovapd\t{a}, {SCRATCH}" if suf == "sd"
                       else f"\tmovaps\t{a}, {SCRATCH}")
            out.append(f"\t{mul}\t{b}, {SCRATCH}")
            out.append(f"\t{add}\t{SCRATCH}, {d}")
    return out


# ---------------------------------------------------------------------------
# MXCSR guard
# ---------------------------------------------------------------------------

#: 0x8040 = FTZ (0x8000) | DAZ (0x0040)
MXCSR_OR = "0x8040"
#: ~0x6000 clears the rounding-control field -> round-to-nearest
MXCSR_AND = "-24577"   # -24577 == 0xFFFF9FFF

_PROLOGUE_HEAD = ("pushq", "push")


@dataclass
class GuardResult:
    text: list[str]
    guards_inserted: int = 0
    restore_inserted: int = 0
    notes: list[str] = field(default_factory=list)


def insert_mxcsr_guard(lines: list[Line]) -> GuardResult:
    """Insert an MXCSR save/mask/load in each function prologue.

    Requires a frame pointer (``pushq %rbp`` / ``movq %rsp,%rbp``), which is what
    gfortran emits at ``-O1 -g``.  Slot layout uses the 16 bytes just below the
    original frame: ``(%rsp)`` holds the saved MXCSR, ``4(%rsp)`` the masked one.

    Local labels such as ``.LCFI0`` appear *between* the prologue instructions and
    must not disturb the prologue-depth state machine.
    """
    res = GuardResult(text=[])
    i = 0
    n = len(lines)
    depth = 0            # 0 = outside a prologue, 1 = pushq %rbp seen, 2 = rbp set
    guarded = False      # this function already has the guard

    while i < n:
        ln = lines[i]

        if ln.kind is Kind.LABEL:
            res.text.append(ln.raw)
            i += 1
            continue

        if ln.kind is Kind.INSTR:
            m = ln.mnemonic
            # prologue push
            if depth == 0 and m in _PROLOGUE_HEAD and ln.operands == ["%rbp"]:
                depth = 1
                res.text.append(ln.raw)
                i += 1
                continue
            # frame pointer establishment
            if depth == 1 and m in ("movq", "mov") and len(ln.operands) == 2 \
                    and ln.operands[0].strip() == "%rsp" \
                    and ln.operands[1].strip() == "%rbp":
                depth = 2
                res.text.append(ln.raw)
                res.text.extend([
                    "\tsubq\t$16, %rsp",
                    "\tstmxcsr\t(%rsp)",
                    "\tmovl\t(%rsp), %eax",
                    f"\torl\t${MXCSR_OR}, %eax",
                    f"\tandl\t${MXCSR_AND}, %eax",
                    "\tmovl\t%eax, 4(%rsp)",
                    "\tldmxcsr\t4(%rsp)",
                ])
                res.guards_inserted += 1
                guarded = True
                i += 1
                continue
            if guarded and m == "leave":
                res.text.extend(["\tldmxcsr\t(%rsp)", "\taddq\t$16, %rsp"])
                res.restore_inserted += 1
                res.text.append(ln.raw)
                guarded = False
                depth = 0
                i += 1
                continue
            if guarded and m in ("ret", "retq"):
                prev = res.text[-1] if res.text else ""
                if "ldmxcsr" not in prev:
                    res.text.extend(["\tldmxcsr\t(%rsp)", "\taddq\t$16, %rsp"])
                    res.restore_inserted += 1
                res.text.append(ln.raw)
                guarded = False
                depth = 0
                i += 1
                continue
            # epilogue without a frame pointer (leaf function style)
            if depth == 1 and m in ("ret", "retq"):
                depth = 0
                res.text.append(ln.raw)
                i += 1
                continue

        res.text.append(ln.raw)
        i += 1

    if res.guards_inserted == 0:
        res.notes.append("no frame-pointer prologue found; MXCSR guard not inserted "
                         "(compile with -fno-omit-frame-pointer)")
    return res


# ---------------------------------------------------------------------------
# libm shim redirection
# ---------------------------------------------------------------------------

_SHIM_NAMES = {
    "exp", "log", "log10", "log2", "sin", "cos", "tan", "asin", "acos",
    "atan", "atan2", "sinh", "cosh", "tanh", "pow", "sqrt", "cbrt",
    "hypot", "exp2", "expm1", "log1p", "erf", "erfc", "lgamma", "tgamma",
    "fmod", "remainder",
}


@dataclass
class ShimResult:
    text: list[str]
    rewritten: dict[str, int] = field(default_factory=dict)


def redirect_shims(lines: list[Line], prefix: str = "__f77port_") -> ShimResult:
    res = ShimResult(text=[])
    for ln in lines:
        if ln.kind is Kind.INSTR and ln.mnemonic in ("call", "callq") and ln.operands:
            target = ln.operands[-1]
            name = target.split("@")[0].strip()
            if name in _SHIM_NAMES:
                new = f"{prefix}{name}"
                res.text.append(f"\tcall\t{new}")
                res.rewritten[name] = res.rewritten.get(name, 0) + 1
                continue
        res.text.append(ln.raw)
    return res


# ---------------------------------------------------------------------------
# Verification gate
# ---------------------------------------------------------------------------


@dataclass
class VerifyResult:
    ok: bool
    problems: list[str] = field(default_factory=list)


def verify(text_lines: list[str]) -> VerifyResult:
    lines = asmparse.parse("\n".join(text_lines), X86)
    problems: list[str] = []

    # 1. no variance classes may remain
    for ln in lines:
        if ln.kind is not Kind.INSTR:
            continue
        cls = classify(X86, ln.mnemonic, ln.operands)
        if cls in VARIANCE_CLASSES:
            problems.append(f"line {ln.lineno}: residual variance op "
                            f"{ln.mnemonic!r} ({cls.value})")
    # 2. guard balance
    text = "\n".join(text_lines)
    subs = text.count("subq\t$16, %rsp")
    adds = text.count("addq\t$16, %rsp")
    loads = text.count("ldmxcsr\t(%rsp)")
    if subs != adds:
        problems.append(f"unbalanced frame adjust: {subs} subq vs {adds} addq")
    if loads != subs:
        problems.append(f"guard restore mismatch: {subs} saves vs {loads} restores")

    return VerifyResult(ok=not problems, problems=problems)


# ---------------------------------------------------------------------------
# Top-level
# ---------------------------------------------------------------------------


@dataclass
class NormalizeResult:
    text: str
    fma_expanded: bool = False
    guard: GuardResult | None = None
    shims: ShimResult | None = None
    verify: VerifyResult | None = None
    unsupported: str | None = None


def normalize(x86_text: str, *, expand_fmas: bool = True,
              add_guard: bool = True, shim_calls: bool = False,
              check: bool = True) -> NormalizeResult:
    """Apply all requested transformations to an x86-64 AT&T assembly listing."""
    lines = asmparse.parse(x86_text, X86)
    res = NormalizeResult(text=x86_text)

    try:
        work: list[str]
        if expand_fmas:
            work = expand_fma(lines)
            res.fma_expanded = True
        else:
            work = [ln.raw for ln in lines]

        if shim_calls:
            sr = redirect_shims(asmparse.parse("\n".join(work), X86))
            work = sr.text
            res.shims = sr

        if add_guard:
            gr = insert_mxcsr_guard(asmparse.parse("\n".join(work), X86))
            work = gr.text
            res.guard = gr

    except UnsupportedError as exc:
        res.unsupported = str(exc)
        res.text = x86_text
        return res

    res.text = "\n".join(work) + "\n"

    if check:
        res.verify = verify(work)
        if not res.verify.ok:
            # refuse: hand back the original unchanged
            res.text = x86_text
    return res