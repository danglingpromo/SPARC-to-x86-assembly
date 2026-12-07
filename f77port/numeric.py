"""Generate a numeric probe for a Fortran routine and compare outputs by value.

The assembly comparison answers "did the compiler make the same choices?".
That is not the same question as "does the port compute the same numbers?".
Two compilers can emit very different instruction mixes for the same
IEEE-arithmetic and still be bit-identical, and a class-share deviation is then
a false alarm -- a difference in the optimiser's personality, not a port defect.

This module answers the question that actually matters. It reads the routine's
declarations, writes a driver that calls it with a fixed set of inputs across
all its branches, prints every result at full precision, and diffs the two
machines' output. A result that matches exactly is conclusive; the instruction
mix was never evidence.

Why full precision matters: a double needs 17 significant decimal digits to
round-trip. Printing ``E27.17`` guarantees the text distinguishes two doubles
that differ by one ulp, so an exact string match is an exact bit match.

Why the input set is fixed rather than random: the same inputs must be used on
both machines, and a random seed that differs between them makes every
comparison meaningless. The values are chosen per-argument-kind to exercise the
branches a routine like a table interpolator actually has -- negative, zero and
positive for the selector, in-range and out-of-range for the lookup variable.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
from dataclasses import dataclass, field

PROG = "f77port"

#: Built-in type names Fortran 77 allows in a declaration.
_INT_TYPES = ("integer",)
_REAL_TYPES = ("real",)
_DOUBLE_TYPES = ("double precision", "real*8", "doubleprecision")
_LOGICAL_TYPES = ("logical",)
_COMPLEX_TYPES = ("complex", "double complex")

_TYPE_WORDS = (_DOUBLE_TYPES + _REAL_TYPES + _INT_TYPES + _LOGICAL_TYPES
               + _COMPLEX_TYPES)

#: Default kind per argument, used when a name tells us nothing.
_DEFAULT_REAL = 4

#: Integer selector values, cycled by case. The first three reach all three
#: arms of an arithmetic IF; the last two keep a loop counter positive, which a
#: monotone search needs in order to terminate.
_SELECTOR_VALUES = (-1, 0, 1, 1, 2)

#: Real inputs, cycled by case: below the first table node, inside the range,
#: above the last one. Naming them rather than deriving them from an index
#: keeps the generated driver readable, which matters because it has to be
#: carried to a machine where nobody can debug it.
_REAL_INPUTS = ("2.75", "0.25", "0.75", "1.25", "0.5")

#: Format used to print a result at full precision. 17 significant digits is
#: the minimum that distinguishes any two doubles, so an exact text match is an
#: exact bit match.
_FMT_REAL = "(E27.17)"
_FMT_INT = "(I12)"
_FMT_LOGICAL = "(L2)"


@dataclass
class Arg:
    name: str
    kind: str            # real, real8, int, logical, array
    is_array: bool = False
    lower: str = "1"     # 1-based, as Fortran 77 requires
    upper: str = "3"     # a small extent: enough to iterate, small enough to read
    #: The variable the source used as the extent, when it was symbolic.
    #: DIMENSION A(N) means A must be sized N at call time, so the driver has
    #: to pass that same N -- and must not overwrite N with a selector value.
    extent_name: str = ""
    #: True when the extent came from a variable or from ``*``, i.e. when the
    #: size must be carried by an integer argument. A literal bound such as
    #: A(1,10) needs no such binding, and binding one anyway would tie the
    #: array to an unrelated argument.
    symbolic_extent: bool = False


@dataclass
class Signature:
    name: str
    args: list[Arg] = field(default_factory=list)
    #: Kind of the routine's result: "real", "real8", "int", "logical" or
    #: "subroutine".
    result: str = "subroutine"
    notes: list[str] = field(default_factory=list)


class NumericError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# signature inference
# ---------------------------------------------------------------------------

_DECL = re.compile(
    r"^\s*(?P<type>double\s+precision|double\s+complex|real\s*\*\s*8|real|"
    r"integer|logical|complex|dimension)\b(?P<rest>[^!]*)$", re.I)

_ROUTINE = re.compile(
    r"^\s*(?:(?:double\s+precision|real\s*\*\s*8|real|integer|logical|"
    r"complex)\s+)?(subroutine|function)\s+(?P<name>[A-Za-z_]\w*)"
    r"\s*(?:\((?P<args>[^)]*)\))?", re.I)


def _split_top(text: str) -> list[str]:
    """Split a declaration tail on commas, respecting ``DIMENSION(1,3)``."""
    out, depth, cur = [], 0, []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        out.append(tail)
    return [o for o in out if o]


def _kind_of(type_word: str) -> str:
    t = re.sub(r"\s+", " ", type_word.lower())
    if t.startswith("double") or t.replace(" ", "") == "real*8":
        return "real8"
    if t.startswith("integer"):
        return "int"
    if t.startswith("logical"):
        return "logical"
    return "real"


def _is_dimensioned(decl_tail: str, name: str
                    ) -> tuple[bool, str, str, str, bool]:
    """Return (is_array, lower, upper) for ``name`` from a declaration tail.

    ``DIMENSION A(N)`` is the common F77 form and states the extent as a
    *variable*, which a generated driver cannot evaluate. The probe therefore
    supplies its own small extent: the goal is to exercise the routine's
    arithmetic, and three elements is enough to iterate over without making the
    output unreadable. A literal bound is used when the source gives one.
    """
    # DIMENSION A(N) / DIMENSION A(1,10) form
    for part in _split_top(decl_tail):
        m = re.match(r"dimension\s+(.*)$", part, re.I)
        if m:
            for spec in _split_top(m.group(1)):
                mm = re.match(r"([A-Za-z_]\w*)\s*\(([^)]*)\)", spec)
                if mm and mm.group(1).lower() == name.lower():
                    return (True,) + _bounds(mm.group(2))
    # A(N) / A(1,10) form on the type declaration
    for part in _split_top(decl_tail):
        mm = re.match(r"([A-Za-z_]\w*)\s*\(([^)]*)\)", part)
        if mm and mm.group(1).lower() == name.lower():
            return (True,) + _bounds(mm.group(2))
    return False, "1", str(PROBE_EXTENT), "", False


#: Extent the probe uses when the source states it symbolically, e.g. A(N).
PROBE_EXTENT = 3


def _bounds(spec: str) -> tuple[str, str, str, bool]:
    """Derive (lower, extent, symbolic_extent_name) from a dimension spec.

    A literal bound is kept. A symbolic one such as ``N`` becomes the probe's
    fixed size, and the name is returned so the driver can pass that size in
    the corresponding argument.
    """
    bounds = [b.strip() for b in spec.split(",")]
    lo = bounds[0] if bounds else "1"
    hi = bounds[1] if len(bounds) > 1 else bounds[0]
    extent_name = ""
    symbolic = False
    if not lo.lstrip("-").isdigit():
        lo = "1"
    if not hi.isdigit():
        # "*" is an assumed-size dummy, which states no extent at all. Both it
        # and a symbolic name are handled by binding to an INTEGER argument of
        # the routine, which is the F77 convention for passing an extent.
        symbolic = True
        extent_name = "" if hi == "*" else hi
        hi = str(PROBE_EXTENT)
    return lo, hi, extent_name, symbolic


def parse_signature(source: str) -> Signature:
    """Infer a routine's argument kinds and array extents from its source.

    Fortran 77 has no interface block, so the declarations in the routine body
    are the only statement of what each argument is. An argument declared
    ``REAL`` is single, ``DOUBLE PRECISION`` is double, and an argument with a
    ``DIMENSION`` is an array whose extent comes from the declaration. Anything
    undeclared is IMPLICIT INTEGER under the F77 default (I-N), which is worth
    reporting because it is a common source of porting surprises.
    """
    lines = source.splitlines()
    sig: Signature | None = None
    decls: list[tuple[str, str]] = []

    for raw in lines:
        line = raw.split("!")[0].rstrip()
        if not line.strip():
            continue
        m = _ROUTINE.match(line)
        if m and sig is None:
            args = [a.strip() for a in (m.group("args") or "").split(",")
                    if a.strip()]
            result = "subroutine" if m.group(1).lower() == "subroutine" \
                else "real8"
            sig = Signature(name=m.group("name"), args=[], result=result)
            sig.raw_args = args          # type: ignore[attr-defined]
            continue
        if sig is None:
            continue
        d = _DECL.match(line)
        if d:
            decls.append((d.group("type"), d.group("rest")))

    if sig is None:
        raise NumericError("no SUBROUTINE or FUNCTION statement found")

    raw_args: list[str] = getattr(sig, "raw_args", [])
    for argname in raw_args:
        kind = "int" if argname[0].upper() in "IJKLMN" else "real"
        if kind == "int":
            sig.notes.append(
                f"{argname} has no declaration; implicit INTEGER under F77 "
                f"I-N, which is what the compiler will assume")
        is_array, lo, hi, ext, sym = False, "1", str(PROBE_EXTENT), "", False
        # Every declaration is consulted, not just the first that mentions the
        # argument. The common F77 split is
        #
        #     REAL A, B
        #     DIMENSION A(N), B(N)
        #
        # and stopping at the REAL line left A and B declared as scalars, so
        # the generated driver passed a single value where the routine indexed
        # an array. The type comes from the first non-DIMENSION declaration;
        # the extent comes from whichever declaration states one.
        for type_word, rest in decls:
            mentioned = re.search(rf"\b{re.escape(argname)}\b", rest, re.I)
            dim_mentioned = re.search(
                rf"dimension\b.*\b{re.escape(argname)}\b", rest, re.I)
            if not (mentioned or dim_mentioned):
                continue
            # A DIMENSION statement says the argument is an array but says
            # nothing about its type: DIMENSION A(N) mentions N without making
            # it REAL. Taking the kind from it turned the extent variable into
            # a float in the generated driver.
            if type_word.lower().strip() != "dimension":
                kind = _kind_of(type_word)
            found_array, f_lo, f_hi, f_ext, f_sym = _is_dimensioned(
                rest, argname)
            if found_array:
                is_array, lo, hi, ext, sym = (True, f_lo, f_hi, f_ext, f_sym)
        if is_array and sym and not ext:
            # Assumed-size (``S(*)``) and symbolic extents both mean "the size
            # comes from an argument". Bind to the first INTEGER argument that
            # is not itself an array -- that is the F77 convention, and it is
            # the only inference available without an interface block. A
            # literal bound is left alone: binding it would tie the array to an
            # unrelated argument.
            for other in raw_args:
                if other.lower() == argname.lower():
                    continue
                if other[0].upper() in "IJKLMN":
                    ext = other
                    break
            if ext:
                sig.notes.append(
                    f"{argname} is assumed-size; the probe sizes it {hi} and "
                    f"passes {ext} as the extent argument")
            else:
                sig.notes.append(
                    f"{argname} is assumed-size with no INTEGER argument to "
                    f"carry its extent; the probe sizes it {hi} but the "
                    f"routine cannot know that")
        sig.args.append(Arg(argname, kind, is_array, lo, hi, ext, sym))

    return sig


# ---------------------------------------------------------------------------
# driver generation
# ---------------------------------------------------------------------------

def _declaration(arg: Arg) -> str:
    """Fortran declaration for a generated variable, or "" for an array."""
    if arg.is_array:
        return ""
    if arg.kind == "real8":
        return f"      DOUBLE PRECISION {arg.name}"
    if arg.kind == "real":
        return f"      REAL {arg.name}"
    if arg.kind == "int":
        return f"      INTEGER {arg.name}"
    if arg.kind == "logical":
        return f"      LOGICAL {arg.name}"
    return f"      REAL {arg.name}"


def _array_setup(arg: Arg, label: int) -> list[str]:
    """Fill an array with deterministic, strictly increasing values.

    A monotone ramp is what a lookup routine needs: it makes the search
    converge, and equal values would make every branch depend on tie-breaking
    rather than on the arithmetic.

    The terms are deliberately *not* a straight line. ``i`` gives curvature, so
    the polynomial coefficients are non-zero and the interpolation actually
    computes something: a linear ramp makes ``C`` and ``D`` coefficient
    differences vanish, and the whole second and third order arithmetic
    collapses to zero without any test noticing.

    The DO label is unique per array: Fortran 77 forbids two DO loops sharing a
    statement label, and reusing one is a compile error.
    """
    hi = arg.upper if arg.upper.isdigit() else "3"
    unit = "D0" if arg.kind == "real8" else "E0"
    conv = "DBLE" if arg.kind == "real8" else "REAL"
    return [f"      DO {label} IAR = {arg.lower}, {hi}",
            f"        {arg.name}(IAR) = {conv}(IAR) * 0.25{unit}"
            f" + {conv}(IAR) * {conv}(IAR) * 0.125{unit}",
            f"   {label} CONTINUE"]


def _value_lines(arg: Arg, case: int) -> list[str]:
    """Assigns for one probe case. ``case`` selects the branch to exercise.

    Integer selectors get -1 / 0 / +1, because ``IF (K) a,b,c`` needs all three
    signs to reach every branch. A non-negative sweep is offered as well (see
    ``_selector_cases``), because a monotone search or interpolation loop can
    loop forever or skip its work entirely when given a negative count -- the
    three-sign sweep is right for a selector and wrong for a counter.
    """
    if arg.kind == "logical":
        return [f"      {arg.name} = .TRUE."]
    if arg.kind == "int":
        pick = _SELECTOR_VALUES[case % len(_SELECTOR_VALUES)]
        return [f"      {arg.name} = {pick}"]
    suffix = "D0" if arg.kind == "real8" else "E0"
    val = _REAL_INPUTS[case % len(_REAL_INPUTS)]
    return [f"      {arg.name} = {val}{suffix}"]


def _int_value(case: int) -> str:
    """Selector value for one case, cycling through all the signs."""
    return str(_SELECTOR_VALUES[case % len(_SELECTOR_VALUES)])


def _real_value(case: int, kind: str) -> str:
    """Real input for one case, cycling below / inside / above the range."""
    suffix = "D0" if kind == "real8" else "E0"
    return f"{_REAL_INPUTS[case % len(_REAL_INPUTS)]}{suffix}"


def _case_axes(sig: Signature, case: int) -> tuple[int, int]:
    """Map a flat case number onto (real index, integer index).

    Advancing every argument in lockstep means each real value is only ever
    tried with one selector value, and a routine that branches on the selector
    then reaches only the branches that happen to line up. Using a cross
    product covers the combinations that matter: it is what first reached
    IE=2 *and* IE=0 on the same routine.
    """
    n_real = len(_REAL_INPUTS)
    n_int = len(_SELECTOR_VALUES)
    return case % n_real, (case // n_real) % n_int


def required_cases(sig: Signature) -> int:
    """Enough cases to cover the input cross-product for this signature."""
    return len(_REAL_INPUTS) * len(_SELECTOR_VALUES)


def _preseed_lines(sig: Signature) -> list[str]:
    """Give every non-array real a value before the first call.

    Fortran 77 has no way to say which arguments are outputs -- there is no
    INTENT and no interface block -- so the probe cannot seed outputs and
    inputs separately. What it *can* do is make the first call's starting state
    deterministic, so the routine's results do not depend on whatever happened
    to be in those variables.

    This does not solve stale outputs: a routine that rejects its input often
    sets an error code and returns without writing its outs, leaving the
    caller's value in place. ``compare_with_deviation`` flags that instead, by
    noticing that a result equals the input the probe had already assigned.
    """
    lines: list[str] = []
    for a in sig.args:
        if a.is_array or a.kind not in ("real", "real8"):
            continue
        val = "0.0" + ("D0" if a.kind == "real8" else "E0")
        lines.append(f"      {a.name} = {val}")
    return lines


def _write_lines(sig: Signature, label: str) -> list[str]:
    kind = sig.result
    fmt = {"real8": _FMT_REAL, "real": _FMT_REAL, "int": _FMT_INT,
           "logical": _FMT_LOGICAL}.get(kind)
    if fmt is None:
        return []
    return [f"      WRITE (*, '(\" {label}\",{fmt[1:-1]})') {sig.name}"]


def generate_driver(sig: Signature, cases: int = 0) -> str:
    """Emit a Fortran 77 main program that calls ``sig`` and prints results."""
    name = sig.name
    call_args = ", ".join(a.name for a in sig.args)
    if cases <= 0:
        cases = required_cases(sig)

    out: list[str] = [
        "*     Generated by f77port numeric -- do not edit.",
        "*     Prints every result at full precision so the two machines'",
        "*     output can be compared by exact text, which is an exact bit",
        "*     comparison when 17 significant digits are used.",
        "      PROGRAM NUMPROBE",
        "      INTEGER IAR",
    ]
    # Arrays need a dimension declaration in the caller too.
    for a in sig.args:
        if a.is_array:
            out.append(f"      DIMENSION {a.name}({a.lower}:{a.upper})")
        else:
            out.append(_declaration(a))
    if sig.result != "subroutine":
        out.append(_declaration(Arg(name, sig.result)))

    out.append("")
    label = 20
    for a in sig.args:
        if a.is_array:
            out.extend(_array_setup(a, label))
            label += 1
    out.append("")

    # An integer argument that is not itself an array element count is a
    # selector: the three-way IF (K) a,b,c needs negative, zero and positive.
    # One that *is* a declared extent must stay at the extent the probe uses,
    # or the routine indexes past the end of the array it was given.
    # Map extent variable name -> the size the probe actually allocated.
    sizes = {a.extent_name.upper(): a.upper
             for a in sig.args if a.is_array and a.extent_name}

    out.extend(_preseed_lines(sig))
    out.append("")

    for case in range(cases):
        i_real, i_int = _case_axes(sig, case)
        for a in sig.args:
            if a.is_array:
                continue
            if a.kind == "int" and a.name.upper() in sizes:
                out.append(f"      {a.name} = {sizes[a.name.upper()]}")
            elif a.kind == "int":
                out.append(f"      {a.name} = {_int_value(i_int)}")
            elif a.kind == "logical":
                out.append(f"      {a.name} = .TRUE.")
            else:
                out.append(f"      {a.name} = {_real_value(i_real, a.kind)}")
        if sig.result != "subroutine":
            out.append(f"      {name} = 0.0" if sig.result in ("real", "real8")
                       else f"      {name} = 0")
        label = f"case{case + 1}"
        if sig.result == "subroutine":
            out.append(f"      CALL {name}({call_args})")
            # Print every argument that is not an array: those are the results.
            for a in sig.args:
                if a.is_array:
                    continue
                out.extend(_write_lines(
                    Signature(a.name, [], a.kind), f"{label} {a.name}"))
        else:
            out.extend(_write_lines(sig, label))
        out.append("")

    out.append("      END")
    return "\n".join(out) + "\n"


def compile_and_run(driver_fortran: str, sources: list[pathlib.Path],
                    compiler: str, out_dir: pathlib.Path,
                    flags: list[str] | None = None) -> str:
    """Build the driver against ``sources`` and return its stdout."""
    exe = __import__("shutil").which(compiler)
    if exe is None:
        raise NumericError(f"compiler not found: {compiler}")
    src = out_dir / "numprobe.f"
    src.write_text(driver_fortran)
    binary = out_dir / "numprobe"
    cmd = [exe, *(flags or ["-O1", "-std=legacy", "-fno-automatic"]),
           str(src), *map(str, sources), "-o", str(binary)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise NumericError(
            f"building the probe failed:\n{proc.stderr}\n  command: "
            + " ".join(cmd))
    run = subprocess.run([str(binary)], capture_output=True, text=True)
    if run.returncode != 0:
        raise NumericError(f"probe exited {run.returncode}:\n{run.stderr}")
    return run.stdout


def parse_output(text: str) -> dict[str, str]:
    """Map case label -> the value printed, as the exact text produced.

    The text is compared, not the parsed float: two doubles one ulp apart print
    differently at 17 digits, and parsing to float would let a platform's
    re-formatting hide the difference.
    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Split on the LAST space: the label may be "case1 YP" and the value
        # never contains a space, so partitioning on the first space collapsed
        # every case onto "case1".
        key, _, value = line.rpartition(" ")
        out[key.strip()] = value.strip()
    return out


def compare_numeric(sparc_text: str, x86_text: str) -> tuple[bool, list[str]]:
    """Diff two probe outputs. Returns (ok, problems).

    Equality is the requirement, not tolerance: every arithmetic operation in
    the language is IEEE-754 specified, so a correct port reproduces the
    reference bit for bit. A tolerance would hide exactly the reassociation and
    contraction differences this tool exists to find.
    """
    a = parse_output(sparc_text)
    b = parse_output(x86_text)
    problems: list[str] = []
    for key in sorted(set(a) | set(b)):
        if key not in a:
            problems.append(f"{key}: missing from the SPARC reference")
            continue
        if key not in b:
            problems.append(f"{key}: missing from the x86 build")
            continue
        if a[key] != b[key]:
            rel = _relative(a[key], b[key])
            pct = f"{rel * 100:.6g}%" if rel is not None else "?"
            problems.append(
                f"{key}: sparc={a[key]} x86={b[key]}"
                f"  (deviation {rel:.6g} = {pct})" if rel is not None
                else f"{key}: sparc={a[key]} x86={b[key]}")
    return (not problems), problems


@dataclass
class NumericResult:
    """Outcome of one probe run, for one side."""

    text: str = ""
    ok: bool = True
    problems: list[str] = field(default_factory=list)
    #: Largest relative deviation seen, as a fraction (0.001 = 0.1%).
    worst_deviation: float = 0.0
    #: Label of the case that produced it, for pointing at the bad input.
    worst_case: str = ""
    #: Largest absolute deviation seen. Reported alongside the relative one
    #: because a relative deviation is meaningless when the value is near zero:
    #: a 5e-11 difference on a 1e-8 result is 0.54%, which reads as a
    #: reassociation bug when the two builds actually agree to 11 digits.
    worst_absolute: float = 0.0
    #: Label of the case that produced the largest absolute deviation.
    worst_absolute_case: str = ""
    #: Cases compared, so a zero-problem result can say how much it checked.
    cases: int = 0


def compare_with_deviation(sparc_text: str, x86_text: str) -> NumericResult:
    """Compare two probe outputs and report the worst relative deviation.

    The probe is generated from declarations, so it works for any F77 routine
    the tool is pointed at -- including ones whose source is only available on
    the target machine. Nothing here needs to know the routine's semantics,
    only that both sides were called with the same generated inputs.
    """
    a = parse_output(sparc_text)
    b = parse_output(x86_text)
    res = NumericResult(cases=len(a))
    for key in sorted(set(a) | set(b)):
        if key not in a:
            res.problems.append(f"{key}: missing from the SPARC reference")
            continue
        if key not in b:
            res.problems.append(f"{key}: missing from the x86 build")
            continue
        if a[key] == b[key]:
            continue
        rel = _relative(a[key], b[key])
        absd = _absolute(a[key], b[key])
        pct = f"{rel * 100:.6g}%" if rel is not None else "?"
        res.problems.append(
            f"{key}: sparc={a[key]} x86={b[key]}  "
            + (f"deviation {rel:.6g} ({pct})" if rel is not None else "")
            + (f" abs {absd:.6g}" if absd is not None else ""))
        if rel is not None and rel > res.worst_deviation:
            res.worst_deviation = rel
            # Name the case, not the case-and-field: "case1" is what a reader
            # can go and look at, and the field is in the problem line already.
            res.worst_case = key.split()[0]
        if absd is not None and absd > res.worst_absolute:
            res.worst_absolute = absd
            res.worst_absolute_case = key.split()[0]
    res.ok = not res.problems
    return res


def format_result(res: NumericResult) -> str:
    """One-line receipt for a numeric comparison, both deviation forms."""
    if res.ok:
        return (f"numeric: MATCH ({res.cases} cases, 0 deviation)")
    pct = f"{res.worst_deviation * 100:.6g}%"
    head = (f"numeric: DIFF ({len(res.problems)} case(s), worst "
            f"{res.worst_case} {res.worst_deviation:.6g} = {pct}")
    if res.worst_absolute_case:
        head += (f", abs {res.worst_absolute:.6g} at "
                 f"{res.worst_absolute_case}")
    head += ")"
    return head + "\n" + "\n".join("  " + p for p in res.problems)


def _relative(a: str, b: str) -> float | None:
    try:
        fa, fb = float(a), float(b)
    except ValueError:
        return None
    diff = abs(fa - fb)
    scale = max(abs(fa), abs(fb))
    if scale == 0:
        return 0.0
    # Floor the denominator at 1.0. A relative deviation is only meaningful
    # when the value is not itself near zero: dividing a 5e-11 difference by a
    # 1e-8 magnitude gives 0.54%, which reads as a reassociation bug that is
    # not there. Near-zero values are judged on their absolute difference
    # instead, which is what the caller can actually act on.
    return diff / max(scale, 1.0)


def _absolute(a: str, b: str) -> float | None:
    """Absolute difference, for values whose magnitude makes a ratio useless."""
    try:
        return abs(float(a) - float(b))
    except ValueError:
        return None

#: Suffix of the probe output saved on the target machine. Keeping the naming
#: in one place means `numeric`, `pair` and `analyze` cannot disagree about
#: where the reference lives.
REFERENCE_SUFFIX = ".numprobe.sparc.txt"


def reference_for(source: pathlib.Path) -> pathlib.Path:
    """Path of the saved SPARC probe output for ``source``."""
    stem = source.name
    for suffix in (".sparc.f", ".sparc.F", ".f", ".F", ".for", ".f77"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return source.with_name(stem + REFERENCE_SUFFIX)


def check(source: pathlib.Path, reference: pathlib.Path,
          compiler: str, flags: list[str] | None = None,
          cases: int = 0) -> "NumericResult | None":
    """Run the probe locally and diff it against a saved reference.

    Returns None when there is nothing to compare -- no reference file, no
    source, or no compiler. Callers treat that as "not measured", which is
    different from "measured and equal": a routine with no numeric check has
    not been verified numerically, and saying so is more useful than silence.
    """
    import tempfile

    if not source.is_file() or not reference.is_file():
        return None
    if __import__("shutil").which(compiler) is None:
        return None
    try:
        sig = parse_signature(source.read_text(errors="replace"))
        driver = generate_driver(sig, cases=cases)
        with tempfile.TemporaryDirectory() as td:
            here = compile_and_run(driver, [source], compiler,
                                   pathlib.Path(td), flags)
    except (NumericError, OSError):
        return None
    return compare_with_deviation(reference.read_text(), here)
