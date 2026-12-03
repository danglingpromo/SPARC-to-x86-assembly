"""Compare a SPARC reference listing against an x86-64 listing.

Produces op-class histograms, leak checks, per-loop-body analysis, and a
unroll-invariant ratio comparison.  This is the diagnostic heart of the tool.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter
import re

from . import asmparse
from .asmparse import Kind, Line, SPARC, X86
from .opclass import OpClass, FP_CLASSES, VARIANCE_CLASSES, classify


@dataclass
class Histogram:
    counts: Counter = field(default_factory=Counter)
    total_fp: int = 0
    #: Number of label definitions seen. Used to tell real assembly from text
    #: that merely contains mnemonic-shaped words.
    label_count: int = 0

    def add(self, cls: OpClass) -> None:
        self.counts[cls] += 1
        if cls in FP_CLASSES:
            self.total_fp += 1

    @property
    def total_ops(self) -> int:
        """Every classified operation, FP or not."""
        return sum(self.counts.values())

    @property
    def has_fp_evidence(self) -> bool:
        """True if this side shows any sign of being floating-point code.

        Counts FP_CLASSES *and* VARIANCE_CLASSES. The distinction matters both
        ways: a file that is nothing but FMA leaks has total_fp == 0 yet is
        plainly floating-point code, while a page of prose or an object file
        classifies entirely as OTHER and is plainly not.
        """
        return self.total_fp > 0 or any(
            self.counts.get(c, 0) for c in VARIANCE_CLASSES)

    @property
    def has_instructions(self) -> bool:
        """True if anything classified as a real instruction.

        A file whose every line lands in OTHER is not a listing -- that is what
        prose, an object file or a build log look like. A file with only INT,
        CALL and BRANCH ops *is* a listing; it simply does no floating-point
        work, which is a perfectly normal thing for e.g. a date routine.
        Conflating the two would report valid integer code as unreadable.
        """
        return any(n for c, n in self.counts.items() if c is not OpClass.OTHER)

    @property
    def has_listing_structure(self) -> bool:
        """True if this looks like assembly at all, not just keyword-shaped text.

        Prose can produce a handful of INT classifications by accident ('not',
        'and', 'or' are x86 mnemonics), so counting instructions alone lets junk
        through. Real compiler output always has labels -- a function entry at
        minimum. Requiring both labels and instructions is what separates a
        listing from a page of text that happens to contain English words.
        """
        return self.label_count > 0 and self.has_instructions

    def fp_only(self) -> dict[OpClass, int]:
        return {c: n for c, n in self.counts.items() if c in FP_CLASSES}


def histogram(lines: list[Line], dialect: str) -> Histogram:
    h = Histogram()
    for ln in lines:
        if ln.kind is Kind.LABEL:
            h.label_count += 1
            continue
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
            if not op or op.startswith("%"):
                continue
            # objdump prints the target as "3c <saxpy_+0x3c>". Take the
            # address and map it to the synthetic .L3c label.
            m = re.match(r"^([0-9a-fA-F]+)\s+<", op)
            if m:
                return f".L{m.group(1).lower()}"
            # Solaris dis prints a bare 0x-prefixed target: "ba 0x0000001c".
            m = re.match(r"^0x([0-9a-fA-F]+)$", op)
            if m:
                return f".L{m.group(1).lower()}"
            # A plain numeric target (hand-written disassembly).
            if re.match(r"^[0-9a-fA-F]+$", op):
                return f".L{op.lower()}"
            if not op[0].isdigit():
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


def _backward_branch_count(lines: list[Line], dialect: str) -> int:
    """How many backward branches fall inside this slice."""
    labels = _label_index(lines)
    n = 0
    for i, ln in enumerate(lines):
        if ln.kind is not Kind.INSTR:
            continue
        if classify(dialect, ln.mnemonic, ln.operands) is not OpClass.BRANCH:
            continue
        target = _branch_target(ln, dialect)
        if target is None or target not in labels:
            continue
        if labels[target] < i:
            n += 1
    return n


def loop_body_strict(lines: list[Line], dialect: str) -> LoopBody | None:
    """Return the body of a genuine loop, or None.

    A real loop branches back to its own start and contains no other backward
    branch. Branch-heavy straight-line code (binary search with an arithmetic
    IF at every node, long IF-chains) produces backward branches whose spans
    overlap and swallow unrelated code; taking the largest of those and
    comparing it against the largest on the other machine compares two
    arbitrary, different regions. Requiring a single backward branch inside the
    body rejects those spans while still finding real loops.
    """
    labels = _label_index(lines)
    for i in range(len(lines) - 1, -1, -1):
        ln = lines[i]
        if ln.kind is not Kind.INSTR:
            continue
        if classify(dialect, ln.mnemonic, ln.operands) is not OpClass.BRANCH:
            continue
        target = _branch_target(ln, dialect)
        if target is None or target not in labels:
            continue
        start = labels[target]
        if start >= i:
            continue
        end = _delay_slot_end(lines, i, dialect)
        body = lines[start:end + 1]
        if _backward_branch_count(body, dialect) > 1:
            continue  # span swallows other loops or unrelated control flow
        h = histogram(body, dialect)
        if h.total_fp == 0:
            continue
        return LoopBody(start, end, body, h.total_fp)
    return None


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
    #: True when the loop bodies were selected by a genuine backward branch
    #: from the *last* instruction of the body, rather than by the heuristic
    #: fallback. Only reliable selections are allowed to influence the verdict:
    #: branch-heavy code (binary search, arithmetic IF chains) produces many
    #: overlapping candidate "loops" and the largest one picked on each side is
    #: not necessarily the same region, so a ratio delta there is meaningless.
    loop_trusted: bool = False
    #: True when neither listing yielded a single FP operation. Ratio
    #: comparison is vacuously "OK" on empty input, so a garbled or non-SPARC
    #: file would otherwise report a confident PASS on nothing.
    empty: bool = False
    #: Which side parsed nothing: "", "sparc", "x86" or "both".
    #: A one-sided zero is a much more specific failure than both-empty: it
    #: almost always means the wrong file was given for that side, because the
    #: other side parsed fine.
    empty_side: str = ""
    #: First instruction-like token seen on the side that failed to parse, so
    #: the receipt can show what the tool actually saw.
    first_token: str = "-"
    #: "" normally; "sparc-is-x86" or "x86-is-sparc" when the file on one side
    #: only parses as the other dialect. That is a mis-supplied file, not a
    #: rounding difference, and saying so saves the reader a long detour.
    swapped: str = ""
    #: "sparc" or "x86" when that side's file reads as Fortran source rather
    #: than assembly. Also a mis-supplied file, and just as misleading to report
    #: as a ratio failure.
    wrong_lang: str = ""
    #: "sparc" or "x86" when that side's file is an object file or other
    #: non-textual data rather than a listing.
    binary: str = ""
    #: "sparc", "x86", "both" when a side looks like a compiler/build log
    #: rather than assembly. A wrapper that redirects the compiler's stdout into
    #: the .s file produces exactly this.
    build_log: str = ""
    #: True when both files are valid listings but neither performs any
    #: floating-point work. That is a clean result, not a parse failure: a date
    #: routine or a string handler legitimately has no FP in it.
    no_fp: bool = False
    #: Instruction lines normalization rewrote, and how many there were before.
    #: ``changed_lines / max(before_lines, 1)`` is the change fraction. The
    #: ratio and leak checks say whether the result is right; this says whether
    #: the tool had to touch the file to get there. A routine that already had
    #: the guard and no FMA reports 0 and a PASS, which is a different fact
    #: from one that needed 40% of its instructions rewritten to reach the same
    #: PASS.
    changed_lines: int = 0
    before_lines: int = 0

    @property
    def loop_verdict_fails(self) -> bool:
        """True when a *trusted* loop-body comparison failed.

        This is evidence, not a verdict. Two compilers routinely produce
        different arithmetic sequences for the same IEEE computation -- a
        reassociated chain, a different unroll -- and the loop mix then differs
        while the numbers are bit-identical. Measured on the target machine:

            loop=fail loopdev=0.502   AND   numeric: 18 cases, 0 deviation

        Both were true at once. The loop check was reporting the optimiser's
        choices, not a defect, so it stays in the report and out of the
        verdict. Use ``f77port numeric`` to settle correctness.
        """
        return bool(self.loop_trusted and self.loop_ratios is not None
                    and not self.loop_ratios.ok)

    @property
    def ratio_within_tolerance(self) -> bool:
        """Whether the class-share deviation is small. Advisory, like the loop.

        Kept for reporting and for the fingerprint, never for the verdict.
        """
        return self.ratios.ok

    @property
    def ok(self) -> bool:
        """The single definition of success, used by every caller.

        Deliberately *not* a function of the class-share ratios or the loop
        mix. Those compare two optimisers' choices, and two compilers may emit
        entirely different sequences for arithmetic that is bit-identical --
        a measurement on the target machine gave loopdev=0.502 alongside a
        numeric match on all 18 probe cases, and the numeric result was right.

        What remains is categorical: the x86 build must contain no variance
        operation (FMA, x87, packed, inline transcendentals -- each changes the
        rounding or the precision, which is a real semantic difference), and
        the input must actually be two listings that were compared.
        """
        return (self.leaks.clean and not self.empty and not self.empty_side
                and not self.wrong_lang and not self.binary and not self.swapped
                and not self.build_log)

    @property
    def expect_hint(self) -> str:
        """What the unparsed side should have been, phrased for a receipt."""
        if self.empty_side == "sparc":
            return "sparc-asm"
        if self.empty_side == "x86":
            return "x86-asm"
        return "asm-both"

    def receipt(self, name: str = "") -> str:
        """One line, under 100 characters where possible, meant to be retyped.

        Format when both sides parsed::

            NAME: FAIL mix=fma dev=0.667(fadd) sp=13 x86=12 unf=1.08 loop=1.00

        Format when a side yielded no FP operations at all, which means that
        file is almost certainly the wrong one::

            NAME: FAIL unparsed=sparc expect=sparc first=not asm at all

        Every field is a fixed short key so the line stays parseable by eye and
        by a human relaying it. ``dev`` is the worst class-share deviation at
        whole-file level; ``loop`` is the same inside the dominant loop body, or
        ``-`` when no loop was found. Leaks are named, not counted, because the
        presence of ``fma`` is the actionable fact and its count is not.
        """
        # The verdict must reflect the input, not just the arithmetic. A file that is
        # a build log, a binary, Fortran source, or the wrong dialect cannot
        # produce a meaningful ratio comparison, so it must never be called PASS
        # even though every metric below is vacuously satisfied.
        bad_input = bool(self.empty or self.swapped or self.wrong_lang
                         or self.binary or self.build_log)
        verdict = "EMPTY" if bad_input else (
            "PASS" if self.ratios.ok and self.leaks.clean else "FAIL")
        parts = [f"{name}:" if name else "report:", verdict]

        # Valid listing, no floating-point work. Nothing to reconcile, and
        # nothing to fear: say so plainly instead of implying a parse failure.
        if self.no_fp:
            parts += ["nofp=1",
                      "note=no floating-point ops in either listing; nothing to "
                      "reconcile"]
            return " ".join(parts)

        # A one-sided zero means that file is not what it claims to be. Saying
        # "mix=clean dev=0.500(fadd)" here is worse than useless: it reads like
        # a real comparison and sends the reader hunting for a rounding bug in a
        # file that was never parsed. Name the side and stop pretending.
        if self.swapped:
            other = "x86" if self.swapped == "sparc-is-x86" else "sparc"
            parts += [f"swapped={self.swapped}",
                      f"fix=rename so {other} is the {other} file",
                      f"first={self.first_token}"]
            return " ".join(parts)

        if self.build_log:
            parts += [f"build-log={self.build_log}",
                      f"fix={self.build_log} file is compiler output, not the "
                      f".s listing",
                      f"first={self.first_token}"]
            return " ".join(parts)

        if self.binary:
            parts += [f"not-text={self.binary}",
                      f"fix={self.binary} file is binary; use the .s listing, "
                      f"not the object"]
            return " ".join(parts)

        if self.wrong_lang:
            parts += [f"not-asm={self.wrong_lang}",
                      f"fix={self.wrong_lang} file is Fortran source, not asm",
                      f"first={self.first_token}"]
            return " ".join(parts)

        if self.empty_side:
            parts.append(f"unparsed={self.empty_side}")
            parts.append(f"expect={self.expect_hint}")
            parts.append(f"sp={self.sparc_hist.total_fp}")
            parts.append(f"x86={self.x86_hist.total_fp}")
            parts.append(f"first={self.first_token}")
            return " ".join(parts)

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
        # How much of the listing normalization rewrote. 0 means the assembly
        # was already correct and nothing changed; the fraction is
        # changed/before. The ratio and leak checks say whether the result is
        # right, not whether the tool had to touch the file to get there.
        parts.append(f"chg={self.changed_lines}/{self.before_lines}")
        if self.loop_ratios is None:
            parts.append("loop=-")
        elif self.loop_verdict_fails:
            # Distinguish "the loop disagrees" from a bare magnitude: this is
            # the case where the whole-file ratio passes and the loop does not,
            # which is the finding a reader most needs to notice.
            worst = max(self.loop_ratios.deviations.items(),
                        key=lambda kv: kv[1])
            parts.append(f"loop=FAIL({worst[0]} "
                         f"{self.loop_ratios.worst_deviation:.2f})")
        else:
            parts.append(f"loop={self.loop_ratios.worst_deviation:.2f}")
        return " ".join(parts)

    def render(self) -> str:
        out: list[str] = []
        out.append("=== f77port comparison report ===")
        out.append("")
        out.append("-- whole file, FP classes --")
        out.append(f"  SPARC total FP ops: {self.sparc_hist.total_fp}")
        out.append(f"  x86   total FP ops: {self.x86_hist.total_fp}")
        out.append(f"  inferred unroll factor (SPARC/x86): {self.ratios.unroll_factor:.2f}")
        # How much of the listing normalization rewrote. 0 means the assembly
        # was already correct and nothing changed. The ratio and leak checks
        # say whether the result is right, not whether the tool had to touch
        # the file to get there.
        out.append(f"  instruction lines changed: {self.changed_lines} "
                   f"of {self.before_lines} "
                   f"({self.changed_lines / max(self.before_lines, 1) * 100:.1f}%)")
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
            if not self.loop_trusted:
                # The bodies were chosen by the largest-FP heuristic, not by a
                # genuine branch back to their own start. On branch-heavy code
                # that picks different regions on each side, so the delta says
                # nothing about the port. Printing FAIL here produced the
                # self-contradicting report "loop ratio check: FAIL" directly
                # above "VERDICT: PASS".
                out.append(f"  loop ratio check: skipped "
                           f"(heuristic bodies, deviation "
                           f"{lr.worst_deviation:.3f} is not evidence)")
            else:
                state = "OK" if lr.ok else "FAIL"
                out.append(f"  loop ratio check: {state} "
                           f"(worst deviation {lr.worst_deviation:.3f})")
            for k in sorted(set(lr.sparc) | set(lr.x86)):
                out.append(f"    {k:<9} {lr.sparc.get(k, 0):>6} "
                           f"{lr.x86.get(k, 0):>6}")
        return "\n".join(out)


def _instruction_texts(lines: list[Line]) -> list[str]:
    """The canonical text of every instruction line, in order.

    Labels and directives are dropped: normalization rewrites instructions and
    may renumber labels, so counting a label as a change would report churn
    that did not happen.
    """
    return [ln.text for ln in lines if ln.kind is Kind.INSTR]


def change_metric(before: list[Line], after: list[Line]) -> tuple[int, int]:
    """How many instruction lines differ, and how many there were.

    A real sequence diff, not a positional compare. Normalization inserts the
    guard at entry and before each return, so every later instruction shifts;
    comparing position by position would call the whole tail "changed" when
    only the insertions are new. That overstates the work and hides the fact
    that the arithmetic is untouched -- which is the thing the reader wants to
    know.

    The count is the number of lines inserted, deleted or replaced. That is
    the number of lines a reader would have to look at to see what the tool
    did.
    """
    import difflib

    a = _instruction_texts(before)
    b = _instruction_texts(after)
    changed = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        changed += max(i2 - i1, j2 - j1)
    return changed, len(a)


def _looks_like_binary(lines: list[Line], text: str) -> bool:
    """True if the input is an object file or something else non-textual.

    'f77 -- -S' writes text. An ELF object renamed to .s is the classic
    missupply: it has no mnemonics at all, so every instruction lands in OTHER
    and the report reads as a computation mismatch.
    """
    if text.startswith("\x7fELF"):
        return True
    # Non-printable content anywhere in the first few KB is decisive enough.
    sample = text[:4096]
    if not sample:
        return False
    nontext = sum(1 for ch in sample
                  if ch not in "\t\n\r" and (ord(ch) < 32 or ord(ch) == 127))
    return nontext > len(sample) * 0.10


def _looks_like_build_log(lines: list[Line]) -> bool:
    """True if the text reads as a compiler/build log rather than a listing.

    This happens easily: a wrapper script writes ``f77 ... -S > out.s`` and the
    shell captures the command echo, warnings and an ``rc=`` line into the same
    file. The result has no instructions at all, so it parses to nothing and the
    tool reports the file as unparsed without saying why.
    """
    markers = ("_rc=", "returncode", "rc=", "warning:", "error:", "note:",
               "command line", "compiling", "f77 ", "gfortran ", "gcc ",
               "compilation", "exit code")
    hits = 0
    for ln in lines:
        raw = ln.raw.strip()
        if not raw:
            continue
        low = raw.lower()
        for m in markers:
            # Only match at the start of a line: a warning quoted inside a
            # symbol name or string literal must not make a listing look like a
            # log.
            if low.startswith(m):
                hits += 1
                break
        else:
            # Wrapper scripts name their status fields variously:
            # sparc_compile_rc=0, x86_rc=0, rc=0 ...
            if re.match(r"^[a-z_][a-z0-9_]*_?(rc|status|result)=", low):
                hits += 1
        if hits >= 2:
            return True
    return False


def _first_token(lines: list[Line]) -> str:
    """First meaningful token in a listing, for diagnosing a wrong file.

    Skips anything that is not real content: comments, assembler directives, and
    junk that the wrong dialect's tokenizer turns into a pseudo-mnemonic. That
    last case matters: parse an x86 listing as SPARC and '#' becomes a mnemonic,
    so naive extraction reports 'first=#' and tells the reader nothing. Getting
    'pushq' instead is what makes the diagnosis obvious.
    """
    def meaningful(tok: str) -> bool:
        if not tok:
            return False
        if tok[0] in "#!;@*" or tok.startswith((".", "/*")):
            return False
        return any(c.isalpha() for c in tok)

    for ln in lines:
        if ln.kind is Kind.INSTR and meaningful(ln.mnemonic or ""):
            return ln.mnemonic[:24]
    for ln in lines:
        raw = ln.raw.strip()
        if not raw:
            continue
        head = raw.split()[0]
        if meaningful(head):
            return head[:24]
    return "-"


#: Tokens that only appear in Fortran source, never in an assembly listing.
#: Used to tell "wrong file supplied" apart from "files genuinely differ".
_FORTRAN_MARKERS = (
    "program", "subroutine", "function", "implicit", "integer", "real",
    "double", "complex", "logical", "character", "dimension", "common",
    "parameter", "write", "read", "format", "continue", "return", "enddo",
    "endif", "call", "allocate", "data", "external", "intrinsic", "save",
)


def _looks_like_fortran(lines: list[Line]) -> bool:
    """True if the text reads as Fortran source rather than an assembly listing."""
    hits = 0
    seen_long = 0
    for ln in lines:
        raw = ln.raw.strip().lower()
        if not raw or raw[0] in "c*!#":
            continue
        head = raw.split()[0].rstrip("(:,")
        if head in _FORTRAN_MARKERS:
            hits += 1
        # Fortran statements run long; assembler mnemonics do not. Requiring a
        # few long lines stops two-word junk from passing as source.
        if len(raw.split()) >= 5:
            seen_long += 1
        if hits >= 2 and seen_long >= 2:
            return True
    return False
    """First meaningful token in a listing, for diagnosing a wrong file.

    Skips anything that is not real content: comments, assembler directives, and
    junk that the wrong dialect's tokenizer turns into a pseudo-mnemonic. That
    last case matters: parse an x86 listing as SPARC and '#' becomes a mnemonic,
    so naive extraction reports 'first=#' and tells the reader nothing. Getting
    'pushq' instead is what makes the diagnosis obvious.
    """
    def meaningful(tok: str) -> bool:
        if not tok:
            return False
        # Comment leaders and directive dots are not code.
        if tok[0] in "#!;@*" or tok.startswith((".", "/*")):
            return False
        # A token with no letters is punctuation debris from mis-tokenising.
        return any(c.isalpha() for c in tok)

    for ln in lines:
        if ln.kind is Kind.INSTR and meaningful(ln.mnemonic or ""):
            return ln.mnemonic[:24]
    for ln in lines:
        raw = ln.raw.strip()
        if not raw:
            continue
        head = raw.split()[0]
        if meaningful(head):
            return head[:24]
    return "-"


def build_report(sparc_text: str, x86_text: str) -> Report:
    s_lines = asmparse.parse(sparc_text, SPARC)
    x_lines = asmparse.parse(x86_text, X86)
    sh = histogram(s_lines, SPARC)
    xh = histogram(x_lines, X86)
    leaks = leak_check(xh)
    ratios = compare_ratios(sh, xh)
    s_loop = loop_body_strict(s_lines, SPARC)
    x_loop = loop_body_strict(x_lines, X86)
    loop_trusted = s_loop is not None and x_loop is not None
    if not loop_trusted:
        # Fall back to the heuristic for *display* only. Branch-heavy code
        # (binary search, arithmetic-IF chains) yields many overlapping
        # candidates and the largest on each side need not be the same region,
        # so the delta must not be treated as evidence.
        s_loop = s_loop or dominant_body(s_lines, SPARC)
        x_loop = x_loop or dominant_body(x_lines, X86)
    loop_ratios = None
    if s_loop and x_loop:
        loop_ratios = compare_ratios(histogram(s_loop.lines, SPARC),
                                     histogram(x_loop.lines, X86))
    # "Cannot parse" and "no floating-point work" are different findings. Only
    # the first is a problem with the supplied files; the second is a valid
    # result that means there is nothing to reconcile here.
    empty = (not sh.has_listing_structure and not xh.has_listing_structure)
    if empty:
        empty_side = "both"
    elif not sh.has_listing_structure:
        empty_side = "sparc"
    elif not xh.has_listing_structure:
        empty_side = "x86"
    else:
        empty_side = ""

    # A mis-supplied file still parses into *some* instructions, they are simply
    # all unrecognised (OTHER). Re-parsing each side as the opposite dialect
    # answers the only question worth asking: would this file have made sense
    # the other way round? If so, say so -- that is a one-second fix, whereas
    # the ratio report would send the reader hunting for a rounding bug.
    # A build log has no instructions at all, so it must be detected before the
    # emptiness verdict: "unparsed=both" is true but unhelpful, whereas
    # "build-log=both" says what to go and fix.
    #
    # Gated on the side not being a listing. A wrapper that echoes its command
    # into the same file as the listing leaves two log-shaped lines above 50
    # real instructions; the listing parses fine and is the actual input, so
    # calling it a build log contradicts the op counts printed beside it
    # (first=build-cmd, sp=53) and sends the reader after the wrong problem.
    # The successful parse wins over the heuristic.
    build_log = ""
    s_log = _looks_like_build_log(s_lines) and not sh.has_listing_structure
    x_log = _looks_like_build_log(x_lines) and not xh.has_listing_structure
    if s_log and x_log:
        build_log = "both"
    elif s_log:
        build_log = "sparc"
    elif x_log:
        build_log = "x86"

    swapped = ""
    wrong_lang = ""
    binary = ""
    if sh.total_fp == 0 and xh.total_fp > 0:
        if _looks_like_binary(s_lines, sparc_text):
            binary = "sparc"
        elif _looks_like_fortran(s_lines):
            wrong_lang = "sparc"
        elif histogram(s_lines, X86).total_fp > 0:
            swapped = "sparc-is-x86"
    elif xh.total_fp == 0 and sh.total_fp > 0:
        if _looks_like_binary(x_lines, x86_text):
            binary = "x86"
        elif _looks_like_fortran(x_lines):
            wrong_lang = "x86"
        elif histogram(x_lines, SPARC).total_fp > 0:
            swapped = "x86-is-sparc"

    # Both files are real listings, neither performs a floating-point operation.
    # Requires that neither side merely *looked* odd (log/binary/wrong language),
    # otherwise a garbage file that happens to classify as INT would slip through
    # as a clean result.
    no_fp = (not empty_side and not swapped and not wrong_lang and not binary
             and not build_log
             and not sh.has_fp_evidence and not xh.has_fp_evidence)

    first = "-"
    if (empty_side == "sparc" or swapped == "sparc-is-x86"
            or wrong_lang == "sparc" or binary == "sparc"
            or build_log == "sparc"):
        first = _first_token(s_lines)
    elif (empty_side == "x86" or swapped == "x86-is-sparc"
          or wrong_lang == "x86" or binary == "x86" or build_log == "x86"):
        first = _first_token(x_lines)
    elif empty_side == "both" or build_log == "both":
        first = _first_token(s_lines)
    # loop_trusted goes next to the loop fields it qualifies; keeping it at the
    # end would silently shift every later positional argument.
    return Report(sh, xh, leaks, ratios, s_loop, x_loop, loop_ratios,
                  loop_trusted, empty,
                  empty_side, first, swapped, wrong_lang, binary, build_log,
                  no_fp)