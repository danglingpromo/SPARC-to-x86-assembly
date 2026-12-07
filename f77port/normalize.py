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

import re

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

#: MXCSR bits the guard must force to SPARC-compatible values:
#:   bit 15 FTZ (flush-to-zero)       -> 0 (gradual underflow)
#:   bit  6 DAZ (denormals-are-zero)   -> 0
#:   bits 13-14 rounding control       -> 00 (round to nearest)
#: AND with ~0xE040 (== -57409) clears all three; exception masks stay set.
MXCSR_CLEAR_MASK = "-57409"
MXCSR_FORCED_ROUND = "0x1F80"        # IEEE default control word (for tests)

#: MXCSR guard slot layout.
#: We reserve 16 bytes *below* the function's own locals and address them
#: relative to %rbp, never %rsp -- the compiler will `subq` further to allocate
#: its locals, which would move %rsp and make an %rsp-relative save unreachable.
#:    -16(%rbp) = saved caller MXCSR    (restored at return)
#:    -12(%rbp) = masked MXCSR          (loaded at entry)
MXCSR_SAVE_SLOT = "-16(%rbp)"
MXCSR_WORK_SLOT = "-12(%rbp)"
GUARD_RESERVE = 16

_PROLOGUE_HEAD = ("pushq", "push")


def _is_guard_slot(op: str) -> bool:
    """True if ``op`` addresses one of the guard's own stack slots.

    Guard slots are addressed relative to %rbp with a per-function offset;
    identify guard ops by mnemonic + register form, not a fixed offset.
    Framed slots are -K(%rbp); leaf slots live in the red zone.
    """
    return (op.endswith("(%rbp)") and op.startswith("-")) or \
           op in ("(%rsp)", "4(%rsp)", "-4(%rsp)", "-8(%rsp)")


@dataclass
class GuardResult:
    text: list[str]
    guards_inserted: int = 0
    restore_inserted: int = 0
    notes: list[str] = field(default_factory=list)


def _frame_size(lines: list[Line], from_idx: int, to_idx: int) -> int:
    """Largest ``subq $N, %rsp`` between two instruction indices (0 if none)."""
    biggest = 0
    for ln in lines[from_idx:to_idx]:
        if ln.kind is not Kind.INSTR:
            continue
        if ln.mnemonic in ("subq", "sub") and len(ln.operands) == 2 \
                and ln.operands[1].strip() == "%rsp":
            imm = ln.operands[0].strip()
            if imm.startswith("$"):
                try:
                    biggest = max(biggest, int(imm[1:]))
                except ValueError:
                    pass
    return biggest


def _deepest_rbp_offset(lines: list[Line], from_idx: int, to_idx: int) -> int:
    """Largest N in any ``-N(%rbp)`` reference (0 if none)."""
    deepest = 0
    for ln in lines[from_idx:to_idx]:
        if ln.kind is not Kind.INSTR:
            continue
        for op in ln.operands:
            op = op.strip()
            if op.endswith("(%rbp)") and op.startswith("-"):
                try:
                    deepest = max(deepest, int(op[1:op.index("(")]))
                except ValueError:
                    pass
    return deepest


def _function_entries(lines: list[Line]) -> list[tuple[str, int]]:
    """Return ``(name, line_index)`` for each function, using symbol directives.

    gcc emits ``.type NAME, @function`` (ELF) or ``.def NAME`` (COFF) right before
    the function label.  We use those, plus ``pushq %rbp`` as a fallback for
    hand-written assembly, to find entry points.
    """
    declared: set[str] = set()
    for ln in lines:
        if ln.kind is not Kind.DIRECTIVE:
            continue
        m = ln.mnemonic or ""
        mt = re.match(r"\.type\s+([\w.$]+)\s*,\s*@?function", m)
        if mt:
            declared.add(mt.group(1))
            continue
        md = re.match(r"\.def\s+([\w.$]+)", m)
        if md:
            declared.add(md.group(1))
            continue
        mg = re.match(r"\.globl\s+([\w.$]+)", m)
        if mg:
            declared.add(mg.group(1))

    entries: list[tuple[str, int]] = []
    for i, ln in enumerate(lines):
        if ln.label and (ln.label in declared or not ln.label.startswith(".")):
            # a non-local label, or one the directives named
            if entries and entries[-1][1] == i:  # pragma: no cover
                # Unreachable: i increments every iteration, so the previous
                # entry can never share this index. Kept as a guard against a
                # future change that yields two labels for one line.
                continue
            entries.append((ln.label, i))
    return entries


@dataclass
class _FunctionSpan:
    """One function body: its name, start index and end index."""

    name: str
    start: int
    end: int

    @property
    def first_instr(self) -> int | None:
        return self._first

    def __post_init__(self) -> None:
        self._first = None  # filled by _spans()


def _spans(lines: list[Line]) -> list[_FunctionSpan]:
    """Divide *lines* into function bodies using the symbol directives.

    Each span's ``end`` is the start of the next function (or EOF), so the
    spans tile the file exactly once.
    """
    entries = _function_entries(lines)
    n = len(lines)
    spans: list[_FunctionSpan] = []
    for k, (name, start) in enumerate(entries):
        end = entries[k + 1][1] if k + 1 < len(entries) else n
        sp = _FunctionSpan(name, start, end)
        sp._first = next((j for j in range(start, end)
                          if lines[j].kind is Kind.INSTR), None)
        spans.append(sp)
    return spans


def _frame_sizes(lines: list[Line], spans: list[_FunctionSpan]
                 ) -> dict[int, int]:
    """Map the ``movq %rsp,%rbp`` index of each framed function to its frame size.

    The size is the largest of the compiler's own ``subq $N, %rsp`` and the
    deepest ``-N(%rbp)`` reference, so the guard slots are placed below
    everything the function already uses.
    """
    frame_at: dict[int, int] = {}
    for sp in spans:
        for j in range(sp.start, sp.end):
            lj = lines[j]
            if lj.kind is Kind.INSTR and lj.mnemonic in ("movq", "mov") \
                    and [o.strip() for o in lj.operands] == ["%rsp", "%rbp"]:
                frame_at[j] = max(_frame_size(lines, j, sp.end),
                                  _deepest_rbp_offset(lines, j, sp.end))
                break
    return frame_at


def _guard_leaf_prologue() -> list[str]:
    """The red-zone MXCSR guard a leaf function gets at entry."""
    return [
        "\tstmxcsr\t-8(%rsp)",
        "\tmovl\t-8(%rsp), %eax",
        f"\tandl\t${MXCSR_CLEAR_MASK}, %eax",
        "\tmovl\t%eax, -4(%rsp)",
        "\tldmxcsr\t-4(%rsp)",
    ]


def _guard_framed_prologue(slots: tuple[str, str]) -> list[str]:
    """The %rbp-anchored MXCSR guard a framed function gets at entry."""
    return [
        f"\tsubq\t${GUARD_RESERVE}, %rsp",
        f"\tstmxcsr\t{slots[0]}",
        f"\tmovl\t{slots[0]}, %eax",
        f"\tandl\t${MXCSR_CLEAR_MASK}, %eax",
        f"\tmovl\t%eax, {slots[1]}",
        f"\tldmxcsr\t{slots[1]}",
    ]


def _guard_leaf_body(lines: list[Line], first: int, end: int,
                     res: GuardResult) -> int:
    """Rewrite a leaf function with a red-zone guard. Returns the new index."""
    res.text.extend(_guard_leaf_prologue())
    res.text.append(lines[first].raw)
    j = first + 1
    while j < end:
        lj = lines[j]
        if lj.kind is Kind.INSTR and lj.mnemonic in ("ret", "retq"):
            res.text.append("\tldmxcsr\t-8(%rsp)")
            res.restore_inserted += 1
        res.text.append(lj.raw)
        j += 1
    return end


def _classify_function(body: list[Line]) -> tuple[bool, bool]:
    """(makes calls, has a frame-pointer prologue) for one function body."""
    has_call = any(b.kind is Kind.INSTR and
                   (b.mnemonic in ("call", "callq")) for b in body)
    has_fp = any(b.kind is Kind.INSTR and b.mnemonic in _PROLOGUE_HEAD
                 and b.operands == ["%rbp"] for b in body)
    return has_call, has_fp


def _red_zone_conflict(body: list[Line]) -> str | None:
    """The first negative %rsp operand in a leaf body, or None.

    A leaf that addresses its own red zone cannot also have the guard live
    there, so this is the "decline rather than corrupt" test.
    """
    for b in body:
        if b.kind is not Kind.INSTR:
            continue
        for o in b.operands:
            o = o.strip()
            if o.startswith("-") and o.endswith("(%rsp)"):
                return o
    return None


def insert_mxcsr_guard(lines: list[Line]) -> GuardResult:
    """Insert an MXCSR save/mask/load into every function, two ways.

    **Framed function** (has ``pushq %rbp`` / ``movq %rsp,%rbp``): slots are
    addressed relative to %rbp, placed below the compiler's own locals (computed
    from the frame size and deepest ``-N(%rbp)`` reference), so they survive the
    function's own stack adjustments.

    **Leaf function** (no frame pointer -- gcc omits it for leaves even with
    ``-fno-omit-frame-pointer``): slots are addressed relative to %rsp with a
    ``subq $16`` that is undone before return.  Leaf functions make no calls, so
    the transient %rsp change cannot desynchronise a call site.

    Functions that make calls always get a frame pointer under
    ``-fno-omit-frame-pointer``, so the two cases partition the input: a
    call-bearing function without a frame pointer is reported, never guessed.
    """
    res = GuardResult(text=[])
    spans = _spans(lines)
    frame_at = _frame_sizes(lines, spans)
    n = len(lines)

    i = 0
    depth = 0
    guarded = False
    slots = ("-16(%rbp)", "-12(%rbp)")

    while i < n:
        ln = lines[i]

        # Only act at a function's first real instruction.
        if ln.kind is not Kind.INSTR:
            res.text.append(ln.raw)
            i += 1
            continue

        # Is this the first instruction of a function? If so, decide the
        # strategy for the whole body up front: framed (handled by the state
        # machine below), leaf (rewritten here in one pass), or declined.
        span = next((s for s in spans if s.start <= i < s.end), None)
        if span is not None and span.first_instr == i:
            body = lines[span.first_instr:span.end]
            has_call, has_fp = _classify_function(body)
            if not has_fp:
                if has_call:
                    res.notes.append(
                        f"{span.name}: makes calls but has no frame pointer; "
                        f"MXCSR guard not inserted (rebuild with "
                        f"-fno-omit-frame-pointer)")
                else:
                    neg = _red_zone_conflict(body)
                    if neg:
                        res.notes.append(
                            f"{span.name}: leaf function addresses its red "
                            f"zone ({neg}); MXCSR guard not inserted to avoid "
                            f"overwriting it. Rebuild with "
                            f"-fno-omit-frame-pointer.")
                    else:
                        i = _guard_leaf_body(lines, i, span.end, res)
                        res.guards_inserted += 1
                        continue

        # ---- framed-function state machine -------------------------------
        m = ln.mnemonic
        if depth == 0 and m in _PROLOGUE_HEAD and ln.operands == ["%rbp"]:
            depth = 1
            res.text.append(ln.raw)
            i += 1
            continue

        if depth == 1 and m in ("movq", "mov") and len(ln.operands) == 2 \
                and ln.operands[0].strip() == "%rsp" \
                and ln.operands[1].strip() == "%rbp":
            depth = 2
            res.text.append(ln.raw)
            frame = frame_at.get(i, 0)
            slots = (f"-{frame + 16}(%rbp)", f"-{frame + 12}(%rbp)")
            res.text.extend(_guard_framed_prologue(slots))
            res.guards_inserted += 1
            guarded = True
            i += 1
            continue

        if guarded and m == "leave":
            # restore before leave: leave pops %rbp, after which our slots are gone
            res.text.append(f"\tldmxcsr\t{slots[0]}")
            res.text.append(ln.raw)
            res.restore_inserted += 1
            guarded = False
            depth = 0
            i += 1
            continue

        if guarded and m in ("pop", "popq") and ln.operands == ["%rbp"]:
            res.text.append(f"\tldmxcsr\t{slots[0]}")
            res.text.append(f"\taddq\t${GUARD_RESERVE}, %rsp")
            res.restore_inserted += 1
            res.text.append(ln.raw)
            guarded = False
            depth = 0
            i += 1
            continue

        if guarded and m in ("ret", "retq"):
            prev = res.text[-1] if res.text else ""
            if "ldmxcsr" not in prev:
                res.text.append(f"\tldmxcsr\t{slots[0]}")
                res.text.append(f"\taddq\t${GUARD_RESERVE}, %rsp")
                res.restore_inserted += 1
            res.text.append(ln.raw)
            guarded = False
            depth = 0
            i += 1
            continue

        if depth == 1 and m in ("ret", "retq"):
            depth = 0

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

    # 2. guard balance -- count only the guard's *own* instructions, never the
    #    compiler's frame setup (which may also use `subq $N, %rsp`).
    instr = [(ln.mnemonic, [o.strip() for o in ln.operands])
             for ln in lines if ln.kind is Kind.INSTR]

    # Every guard save introduces a slot; every return path must restore *some*
    # saved slot.  Leaf functions legitimately restore more times than they save
    # (one restore per `ret`), so we check per-function, not by global totals.
    saves = 0
    restores = 0
    for i, (m, ops) in enumerate(instr):
        if m == "stmxcsr" and len(ops) == 1 and _is_guard_slot(ops[0]):
            saves += 1
        elif m == "ldmxcsr" and len(ops) == 1 and _is_guard_slot(ops[0]):
            restores += 1

    # A guard that saves must restore at least once; every `ret` inside a guarded
    # function must be preceded (within a few instructions) by a restore.
    if saves and restores == 0:
        problems.append("guards inserted but never restored")

    # 3. The guard must never move %rsp. Slots are %rbp-addressed so they stay
    # reachable whatever the compiler does with the stack; a guard that adjusts
    # %rsp shifts every %rsp-relative offset and silently corrupts stack
    # arguments and spills. Cheap to check statically, so do not trust the
    # emitter.
    for i, (m, ops) in enumerate(instr):
        if m not in ("subq", "sub", "addq", "add"):
            continue
        if len(ops) != 2 or ops[1].strip() != "%rsp":
            continue
        # Moving %rsp is fine when the guard slot is addressed from another
        # register (the %rbp form reserves a little space and stores to
        # -K(%rbp), which does not move). It is fatal when the slot itself is
        # %rsp-relative, because then the store lands at a shifted address and
        # every compiler-emitted %rsp offset is off by the same amount.
        for wm, wo in instr[i + 1:i + 3]:
            if wm == "stmxcsr" and len(wo) == 1 and "%rsp" in wo[0]:
                problems.append(
                    f"instruction {i}: guard stores {wo[0]} after adjusting "
                    f"%rsp; every %rsp-relative offset in the function is "
                    f"shifted and stack arguments are corrupted -- use %rbp or "
                    f"the red zone")
                break

    # Red-zone slots must stay inside the red zone: negative and above -128.
    # (An %rbp-relative slot is checked by construction and needs no range.)
    for ln in lines:
        if ln.kind is not Kind.INSTR or ln.mnemonic not in ("stmxcsr", "ldmxcsr"):
            continue
        for op in (o.strip() for o in ln.operands):
            if not op.endswith("(%rsp)"):
                continue
            try:
                off = int(op[:-len("(%rsp)")], 0)
            except ValueError:
                continue
            if off >= 0 or off < -128:
                problems.append(
                    f"line {ln.lineno}: guard slot {op} is outside the red "
                    f"zone (-128..-1) and may be clobbered")

    # Count rets not preceded by a restore within the previous 4 instructions.
    # Per-function, not global: once any function carries a guard, a global
    # "saves > 0" test demands a restore before every ret in the file,
    # including deliberately unguarded leaves. A symbol definition -- a label
    # in column 0 that is not a local .L label -- starts a new function.
    fn_guarded = False
    idx = -1
    for ln in lines:
        if ln.kind is Kind.LABEL:
            name = ln.raw.strip().rstrip(":")
            if name and not name.startswith(".L") and not name.startswith("#"):
                fn_guarded = False
            continue
        if ln.kind is not Kind.INSTR:
            continue
        idx += 1
        m = ln.mnemonic
        ops = [o.strip() for o in ln.operands]
        if m == "stmxcsr" and len(ops) == 1 and _is_guard_slot(ops[0]):
            fn_guarded = True
            continue
        if m in ("ret", "retq") and fn_guarded:
            window = instr[max(0, idx - 4):idx]
            if not any(wm == "ldmxcsr" and len(wo) == 1
                       and _is_guard_slot(wo[0]) for wm, wo in window):
                problems.append(f"ret at instruction {idx} has no MXCSR "
                                f"restore nearby")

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
    notes: list[str] = field(default_factory=list)
    #: The intensity level that produced this result, for the report.
    level: str = ""


#: Normalization intensity, in the spirit of ``-O`` levels: each step applies
#: more transformations and carries more risk of changing behaviour in a way
#: the verify gate cannot see.
#:
#: ``safe`` (default) is purely mechanical: split FMAs (SPARC has none, so the
#: fused rounding is wrong) and insert the MXCSR guard (SPARC has no FTZ/DAZ).
#: ``aggressive`` also redirects libm calls to the Sun-compatible shims, which
#: changes which implementation computes a transcendental -- opt-in, because it
#: trades bit-identity for behavioural identity and only the numeric probe can
#: say whether the trade was worth it. ``experimental`` is reserved for
#: transformations that rewrite arithmetic rather than repair it.
LEVELS = ("safe", "aggressive", "experimental")

#: What each level turns on, as data so the CLI help and the code cannot
#: disagree about what "aggressive" means.
LEVEL_OPTIONS = {
    "safe": dict(expand_fmas=True, add_guard=True, shim_calls=False),
    "aggressive": dict(expand_fmas=True, add_guard=True, shim_calls=True),
    "experimental": dict(expand_fmas=True, add_guard=True, shim_calls=True),
}


def options_for(level: str) -> dict[str, bool]:
    """Transformation switches for an intensity level.

    Raises ``ValueError`` on an unknown level rather than falling back to the
    default: a typo that silently produced the safe set would look like the
    aggressive run the caller asked for.
    """
    try:
        return dict(LEVEL_OPTIONS[level])
    except KeyError:
        raise ValueError(
            f"unknown intensity {level!r}; choose from {', '.join(LEVELS)}"
        ) from None


def already_guarded(lines: list[Line]) -> bool:
    """True if this listing already carries an MXCSR guard.

    Twice-normalizing used to nest a second guard inside the first: the
    prologue got two ``stmxcsr``/``ldmxcsr`` pairs and two 16-byte frame
    reservations.  The verify gate did not catch it because it checks that a
    guard *exists*, not that it exists once.  Detecting the marker keeps
    ``normalize`` idempotent, which matters because callers reasonably re-run
    it over their own output.
    """
    for ln in lines:
        if ln.kind is Kind.INSTR and ln.mnemonic == "stmxcsr":
            return True
    return False


def normalize(x86_text: str, *, expand_fmas: bool = True,
              add_guard: bool = True, shim_calls: bool = False,
              check: bool = True, level: str = "") -> NormalizeResult:
    """Apply the requested transformations to an x86-64 AT&T assembly listing.

    ``level`` selects a preset from :data:`LEVEL_OPTIONS` and overrides the
    individual switches. Passing both is a caller error: the explicit switches
    would be silently ignored, which is the kind of quiet mismatch this tool
    exists to catch.
    """
    if level:
        opts = options_for(level)
        expand_fmas = opts["expand_fmas"]
        add_guard = opts["add_guard"]
        shim_calls = opts["shim_calls"]

    lines = asmparse.parse(x86_text, X86)
    res = NormalizeResult(text=x86_text, level=level or "safe")

    # Re-running over already-normalized output must not stack a second guard.
    if add_guard and already_guarded(lines):
        add_guard = False
        res.notes.append("already guarded: MXCSR guard not inserted again")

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
            # A function whose guard could not be inserted is a correctness
            # caveat the caller must see, not a detail to swallow. Surfacing it
            # here is what stops "guard silently omitted" from looking like a
            # successful port.
            res.notes.extend(gr.notes)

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