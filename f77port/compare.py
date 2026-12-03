"""Compare a SPARC reference listing against an x86-64 listing.

Produces op-class histograms, leak checks, per-loop-body analysis, and a
unroll-invariant ratio comparison.  This is the diagnostic heart of the tool.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter

from . import asmparse
from .asmparse import Kind, Line, SPARC, X86
from .opclass import OpClass, FP_CLASSES, VARIANCE_CLASSES, classify


@dataclass
class Histogram:
    counts: Counter = field(default_factory=Counter)
    total_fp: int = 0

    def add(self, cls: OpClass) -> None:
        self.counts[cls] += 1
        if cls in FP_CLASSES:
            self.total_fp += 1

    def fp_only(self) -> dict[OpClass, int]:
        return {c: n for c, n in self.counts.items() if c in FP_CLASSES}


def histogram(lines: list[Line], dialect: str) -> Histogram:
    h = Histogram()
    for ln in lines:
        if ln.kind is not Kind.INSTR:
            continue
        cls = classify(dialect, ln.mnemonic, ln.operands)
        h.add(cls)
    return h


# ---------------------------------------------------------------------------
# Loop bodies
# ---------------------------------------------------------------------------


@dataclass
class LoopBody:
    start_idx: int
    end_idx: int
    lines: list[Line]
    fp_count: int


def _branch_target(ln: Line, dialect: str) -> str | None:
    """Return the branch target label for an unconditional/conditional branch."""
    if ln.kind is not Kind.INSTR:
        return None
    if dialect == SPARC:
        for op in ln.operands:
            op = op.strip()
            if op and not op.startswith("%") and not op[0].isdigit():
                return op
        return None
    # x86 AT&T: target is last operand
    if not ln.operands:
        return None
    t = ln.operands[-1].strip()
    if t.startswith(".") or t.isidentifier() or t.startswith("."):
        return t
    return None


def _label_index(lines: list[Line]) -> dict[str, int]:
    idx: dict[str, int] = {}
    for i, ln in enumerate(lines):
        if ln.label:
            idx.setdefault(ln.label, i)
    return idx


def _delay_slot_end(lines: list[Line], branch_index: int,
                    dialect: str) -> int:
    """Index of the last instruction that executes as part of a loop iteration.

    SPARC has *branch delay slots*: the instruction after a branch executes
    whether or not the branch is taken, so a loop body ends one instruction
    past the branch, not at it.  Slicing at the branch silently drops that
    instruction, and gfortran puts real work there -- commonly the final
    ``faddd`` of a reduction.  That made a correct loop look like it had one
    fewer FP op than x86's, reported as "different computation".

    x86 has no delay slot, so this is a no-op there.
    """
    if dialect != SPARC:
        return branch_index
    j = branch_index + 1
    while j < len(lines):
        if lines[j].kind is Kind.INSTR:
            return j
        # A label or directive here means the branch was not directly
        # followed by an instruction; do not invent one.
        if lines[j].kind is Kind.LABEL:
            return branch_index
        j += 1
    return branch_index


def loop_bodies(lines: list[Line], dialect: str) -> list[LoopBody]:
    """Find backward branches and return the enclosing bodies.

    A body is the slice ``[label_target_index, last_index]`` inclusive, where
    ``last_index`` accounts for a SPARC branch delay slot.
    """
    labels = _label_index(lines)
    bodies: list[LoopBody] = []
    for i, ln in enumerate(lines):
        if ln.kind is not Kind.INSTR:
            continue
        cls = classify(dialect, ln.mnemonic, ln.operands)
        if cls is not OpClass.BRANCH:
            continue
        target = _branch_target(ln, dialect)
        if target is None:
            continue
        if target not in labels:
            continue
        start = labels[target]
        if start >= i:
            continue  # not a backward branch
        end = _delay_slot_end(lines, i, dialect)
        body = lines[start:end + 1]
        h = histogram(body, dialect)
        if h.total_fp == 0:
            continue
        bodies.append(LoopBody(start, end, body, h.total_fp))
    return bodies


def dominant_body(lines: list[Line], dialect: str) -> LoopBody | None:
    bodies = loop_bodies(lines, dialect)
    if not bodies:
        return None
    return max(bodies, key=lambda b: b.fp_count)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@dataclass
class LeakReport:
    leaks: dict[str, int] = field(default_factory=dict)

    @property
    def clean(self) -> bool:
        return not self.leaks


def leak_check(x86_hist: Histogram) -> LeakReport:
    """Any VARIANCE_CLASS on the x86 side is a hard failure."""
    rep = LeakReport()
    for cls in VARIANCE_CLASSES:
        n = x86_hist.counts.get(cls, 0)
        if n:
            rep.leaks[cls.value] = n
    return rep


@dataclass
class RatioComparison:
    sparc: dict[str, int]
    x86: dict[str, int]
    sparc_total: int
    x86_total: int
    only_in_sparc: list[str] = field(default_factory=list)
    only_in_x86: list[str] = field(default_factory=list)
    worst_deviation: float = 0.0
    deviations: dict[str, float] = field(default_factory=dict)
    unroll_factor: float = 1.0

    @property
    def ok(self) -> bool:
        return (not self.only_in_sparc and not self.only_in_x86
                and self.worst_deviation <= 0.25)


def _shares(d: dict[OpClass, int]) -> dict[str, float]:
    total = sum(d.values())
    if total == 0:
        return {}
    return {c.value: n / total for c, n in d.items()}


def compare_ratios(a: Histogram, b: Histogram) -> RatioComparison:
    """Compare FP-class *shares* (unroll-invariant)."""
    fa, fb = a.fp_only(), b.fp_only()
    sa, sb = _shares(fa), _shares(fb)
    keys = sorted(set(sa) | set(sb))
    deviations = {k: abs(sa.get(k, 0.0) - sb.get(k, 0.0)) for k in keys}
    only_a = [k for k in sa if k not in sb and fa.get(
        next(c for c in fa if c.value == k), 0) > 0]
    only_b = [k for k in sb if k not in sa and fb.get(
        next(c for c in fb if c.value == k), 0) > 0]
    # robust only-in detection
    only_a = [k for k in sa if k not in sb and sa[k] > 0.01]
    only_b = [k for k in sb if k not in sa and sb[k] > 0.01]
    worst = max(deviations.values()) if deviations else 0.0

    # infer unroll factor from absolute totals of a stable class (FADD usually)
    unroll = 1.0
    if fa and fb:
        tot_a = sum(fa.values())
        tot_b = sum(fb.values())
        if tot_b:
            unroll = tot_a / tot_b

    return RatioComparison(
        sparc={c.value: n for c, n in fa.items()},
        x86={c.value: n for c, n in fb.items()},
        sparc_total=sum(fa.values()),
        x86_total=sum(fb.values()),
        only_in_sparc=only_a,
        only_in_x86=only_b,
        worst_deviation=worst,
        deviations=deviations,
        unroll_factor=unroll,
    )


@dataclass
class Report:
    """Comparison of one SPARC listing against one x86 listing.

    ``receipt()`` is the important part for human-in-the-loop use: it renders
    everything that matters as a single line short enough to retype or read out
    over a phone. The full ``render()`` is for a terminal you are sitting at.
    """

    sparc_hist: Histogram
    x86_hist: Histogram
    leaks: LeakReport
    ratios: RatioComparison
    sparc_loop: LoopBody | None
    x86_loop: LoopBody | None
    loop_ratios: RatioComparison | None
    #: True when neither listing yielded a single FP operation. Ratio
    #: comparison is vacuously "OK" on empty input, so a garbled or non-SPARC
    #: file would otherwise report a confident PASS on nothing.
    empty: bool = False

    def receipt(self, name: str = "") -> str:
        """One line, under 100 characters where possible, meant to be retyped.

        Format::

            NAME: FAIL mix=+fma/x87 dev=0.667 sp=13 x86=12 unf=1.08 loop=1.00

        Every field is a fixed short key so the line stays parseable by eye and
        by a human relaying it. ``dev`` is the worst class-share deviation at
        whole-file level; ``loop`` is the same inside the dominant loop body, or
        ``-`` when no loop was found. Leaks are named, not counted, because the
        presence of ``fma`` is the actionable fact and its count is not.
        """
        verdict = "EMPTY" if self.empty else (
            "PASS" if self.ratios.ok and self.leaks.clean else "FAIL")
        parts = [f"{name}:" if name else "report:", verdict]

        bad = sorted(self.leaks.leaks)
        parts.append("mix=" + ("clean" if not bad else ",".join(bad)))

        # Name the single worst-offending class; a bare number hides which
        # operation moved, which is the thing worth relaying.
        dev = self.ratios.worst_deviation
        worst = ""
        if self.ratios.deviations:
            cls, val = max(self.ratios.deviations.items(), key=lambda kv: kv[1])
            if val >= 0.001:
                worst = f"({cls})"
        parts.append(f"dev={dev:.3f}{worst}")

        only = sorted(self.ratios.only_in_sparc) + sorted(self.ratios.only_in_x86)
        if only:
            parts.append("only=" + ",".join(only))

        parts.append(f"sp={self.sparc_hist.total_fp}")
        parts.append(f"x86={self.x86_hist.total_fp}")
        parts.append(f"unf={self.ratios.unroll_factor:.2f}")
        parts.append("loop=" + (f"{self.loop_ratios.worst_deviation:.2f}"
                                if self.loop_ratios else "-"))
        return " ".join(parts)

    def render(self) -> str:
        out: list[str] = []
        out.append("=== f77port comparison report ===")
        out.append("")
        out.append("-- whole file, FP classes --")
        out.append(f"  SPARC total FP ops: {self.sparc_hist.total_fp}")
        out.append(f"  x86   total FP ops: {self.x86_hist.total_fp}")
        out.append(f"  inferred unroll factor (SPARC/x86): {self.ratios.unroll_factor:.2f}")
        out.append("")
        out.append("  class     SPARC   x86")
        for k in sorted(set(self.ratios.sparc) | set(self.ratios.x86)):
            out.append(f"  {k:<9} {self.ratios.sparc.get(k, 0):>6} "
                       f"{self.ratios.x86.get(k, 0):>6}")
        out.append("")
        if self.empty:
            out.append("-- WARNING --")
            out.append("  no FP operations parsed from either listing; every")
            out.append("  check below passes vacuously and proves nothing.")
            out.append("")
        out.append("-- ratio check (unroll-invariant) --")
        if self.ratios.ok:
            out.append(f"  OK: worst class-share deviation "
                       f"{self.ratios.worst_deviation:.3f}")
        else:
            if self.ratios.only_in_sparc:
                out.append(f"  FAIL: classes only on SPARC side: "
                           f"{', '.join(self.ratios.only_in_sparc)}")
            if self.ratios.only_in_x86:
                out.append(f"  FAIL: classes only on x86 side: "
                           f"{', '.join(self.ratios.only_in_x86)}")
            if self.ratios.worst_deviation > 0.25:
                big = max(self.ratios.deviations.items(), key=lambda kv: kv[1])
                out.append(f"  FAIL: class {big[0]} share differs by {big[1]:.3f}")
        out.append("")
        out.append("-- variance-leak check (x86 must be clean) --")
        if self.leaks.clean:
            out.append("  OK: no FMA / x87 / packed / inline-transcendental ops")
        else:
            for k, v in self.leaks.leaks.items():
                out.append(f"  FAIL: {k} x{v} present on x86 side "
                           f"(fix with -ffp-contract=off / -mfpmath=sse / "
                           f"-fno-tree-vectorize)")
        if self.loop_ratios is not None:
            out.append("")
            out.append("-- dominant loop body --")
            out.append(f"  SPARC body lines {self.sparc_loop.start_idx}-"
                       f"{self.sparc_loop.end_idx}, {self.sparc_loop.fp_count} FP ops")
            out.append(f"  x86   body lines {self.x86_loop.start_idx}-"
                       f"{self.x86_loop.end_idx}, {self.x86_loop.fp_count} FP ops")
            lr = self.loop_ratios
            state = "OK" if lr.ok else "FAIL"
            out.append(f"  loop ratio check: {state} "
                       f"(worst deviation {lr.worst_deviation:.3f})")
            for k in sorted(set(lr.sparc) | set(lr.x86)):
                out.append(f"    {k:<9} {lr.sparc.get(k, 0):>6} "
                           f"{lr.x86.get(k, 0):>6}")
        return "\n".join(out)


def build_report(sparc_text: str, x86_text: str) -> Report:
    s_lines = asmparse.parse(sparc_text, SPARC)
    x_lines = asmparse.parse(x86_text, X86)
    sh = histogram(s_lines, SPARC)
    xh = histogram(x_lines, X86)
    leaks = leak_check(xh)
    ratios = compare_ratios(sh, xh)
    s_loop = dominant_body(s_lines, SPARC)
    x_loop = dominant_body(x_lines, X86)
    loop_ratios = None
    if s_loop and x_loop:
        loop_ratios = compare_ratios(histogram(s_loop.lines, SPARC),
                                     histogram(x_loop.lines, X86))
    empty = sh.total_fp == 0 and xh.total_fp == 0
    return Report(sh, xh, leaks, ratios, s_loop, x_loop, loop_ratios, empty)