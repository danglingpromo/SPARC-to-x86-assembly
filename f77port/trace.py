"""From a program input file to the source files most likely to explain it.

The situation: a program produces a wrong number when run on a particular input.
The cause is somewhere in a chain of calls, and the chain may leave the program
and enter a linked library. Reading every file is not an option; guessing is
worse, because a wrong guess costs a rebuild and a test run on a machine that is
not fast.

So the input file is used as evidence. It is scanned for the tokens it contains
-- numbers, names, keywords -- and each routine in the call graph is scored by
how much of that evidence it could plausibly consume:

* **A name in the input that matches a routine or a variable** is strong
  evidence. An input file that says ``SPLINE`` or ``TENSION`` is naming the
  thing it configures.
* **A number in the input that appears in the source** is strong evidence. A
  tolerance of ``1.0e-8`` written in the input and again in a comparison is not
  a coincidence.
* **A routine on the path from the entry point to a matched routine** is
  evidence by association: if the input reaches ``TRIDIAG``, then ``SPLINE``
  which calls it is also a candidate, because the wrong number may be produced
  before or after the call.
* **A routine that reads input at all** (``READ``, ``fscanf``, ``getenv``) is
  weak evidence, because it is where the input enters the program.

The output is a ranked list with the reason for each rank, never a single
answer. The reader is a person deciding where to look, and a bare "fix this
file" would be a guess dressed up as a conclusion.
"""

from __future__ import annotations

import pathlib
import re
from collections import deque

from . import callgraph, srcscan

#: Tokens too common to be evidence. A number like 1 or 0 appears everywhere.
_STOPWORDS = frozenset("""
a an the and or not if then else end do to of in on at by for with from is are
was were be been being this that these those it its as
""".split())

#: Fortran/C statements that mean "this routine consumes external input".
_INPUT_MARKERS = (
    "read", "read(", "fscanf", "scanf", "fgets", "getline", "getenv",
    "get_command_argument", "command_argument_count", "iargc", "getarg",
    "open", "fopen", "fread", "getc", "fgetc",
)

#: A number in a source file, for numeric comparison against the input.
_SOURCE_NUMBER = re.compile(
    r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eEdD][+-]?\d+)?")


def _numbers_in(text: str) -> set[str]:
    """Every number in *text*, normalised the same way as the input's.

    A textual match is not enough: the input says ``1.0e-8`` and the source
    says ``1.0E-8``, and those are the same constant. Comparing the parsed
    values is the only way to see that.
    """
    out: set[str] = set()
    for m in _SOURCE_NUMBER.finditer(text):
        out.add(_normalise_number(m.group(0)))
    return out

#: An identifier in the input. A single letter is kept: ``N`` and ``X`` are the
#: most common variable names in a numeric Fortran program, and dropping them
#: would lose the strongest evidence a namelist input offers.
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: Default weights. Tuned so a name match outranks a number match, which
#: outranks proximity, which outranks "reads input". The absolute values do not
#: matter; the ordering does, and it is asserted in the tests.
#:
#: These are defaults, not the last word: ``graph.weights`` in the config file
#: overrides any of them, because a project may know better than the tool --
#: a codebase where every routine reads input, for instance, needs
#: ``reads_input`` turned down or it drowns the real signal.
W_NAME = 10.0
W_NUMBER = 6.0
W_CALLER = 3.0
W_CALLEE = 2.0
W_READS_INPUT = 1.5
W_DEFINED_HERE = 1.0

#: Bonus for being on the data path out of an input-reading routine. The wrong
#: number enters where the input is read and travels along the call chain, so
#: distance from that point is real evidence -- and it is the only evidence
#: available when the input file is bare numbers with no names in it.
W_ON_PATH = 4.0

#: How fast the path bonus decays per call. A routine two calls from the reader
#: is still a good candidate; one ten calls away is not.
PATH_DECAY = 0.75

#: Config key -> module constant, so a config file can override a weight
#: without the caller having to know the constant's name.
_WEIGHT_KEYS = {
    "name": "W_NAME",
    "number": "W_NUMBER",
    "caller": "W_CALLER",
    "callee": "W_CALLEE",
    "reads_input": "W_READS_INPUT",
    "defined_here": "W_DEFINED_HERE",
    "on_path": "W_ON_PATH",
    "path_decay": "PATH_DECAY",
}


class Weights:
    """The ranking weights, resolved from defaults plus any config override.

    Passed explicitly rather than read from module globals so two traces with
    different configs cannot interfere, and so a test can pin the numbers it
    asserts on.
    """

    __slots__ = tuple(_WEIGHT_KEYS)

    def __init__(self, overrides: dict | None = None) -> None:
        for key, const in _WEIGHT_KEYS.items():
            setattr(self, key, globals()[const])
        for key, value in (overrides or {}).items():
            if key in _WEIGHT_KEYS:
                setattr(self, key, float(value))

    def as_dict(self) -> dict:
        return {key: getattr(self, key) for key in _WEIGHT_KEYS}


class TraceError(RuntimeError):
    """The input file could not be used as evidence."""


class Evidence:
    """One reason a routine scored."""

    __slots__ = ("kind", "detail", "weight")

    def __init__(self, kind: str, detail: str, weight: float) -> None:
        self.kind = kind
        self.detail = detail
        self.weight = weight

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Evidence {self.kind} {self.detail} {self.weight}>"


class Candidate:
    """A routine, its score, and why it scored."""

    __slots__ = ("key", "node", "score", "evidence")

    def __init__(self, key: str, node: callgraph.Node) -> None:
        self.key = key
        self.node = node
        self.score = 0.0
        self.evidence: list[Evidence] = []

    def add(self, kind: str, detail: str, weight: float) -> None:
        self.score += weight
        self.evidence.append(Evidence(kind, detail, weight))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Candidate {self.node.name} {self.score:.1f}>"


class TraceResult:
    """The ranked candidates for one input file."""

    def __init__(self, input_path: pathlib.Path) -> None:
        self.input_path = input_path
        self.candidates: list[Candidate] = []
        self.tokens: dict[str, list[str]] = {"names": [], "numbers": []}
        self.notes: list[str] = []

    def top(self, n: int = 10) -> list[Candidate]:
        return self.candidates[:n]

    def files(self, n: int = 10) -> list[pathlib.Path]:
        """The distinct source files of the top *n* candidates, best first."""
        out: list[pathlib.Path] = []
        for c in self.top(n):
            if c.node.file not in out:
                out.append(c.node.file)
        return out


# ---------------------------------------------------------------------------
# Reading the input file
# ---------------------------------------------------------------------------


def read_tokens(path: pathlib.Path) -> dict[str, list[str]]:
    """Extract the names and numbers an input file contains.

    The file is read as text whatever it is: a namelist, a CSV, a batch script,
    a JSON config. Anything that is not text is refused, because a binary input
    carries no tokens a source file could match and pretending otherwise would
    produce a confident empty answer.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise TraceError(f"cannot read {path}: {exc}") from exc

    if b"\x00" in raw[:4096]:
        raise TraceError(f"{path} looks binary; supply the text input file")

    text = raw.decode("utf-8", errors="replace")

    names: list[str] = []
    for m in _WORD.finditer(text):
        word = m.group(0)
        # A single letter is only evidence when it is a plausible variable
        # name, not when it is a stray character in prose. Requiring it to be
        # uppercase, or to be one of the conventional numeric names, keeps
        # "a" in a sentence from matching every routine -- and it is why the
        # stopword test below is skipped for a single letter: "A" is a routine
        # name, "a" is an article.
        if len(word) == 1:
            if not (word.isupper() or word in "nximj"):
                continue
        elif word.lower() in _STOPWORDS:
            continue
        if word not in names:
            names.append(word)

    numbers: list[str] = []
    for m in _SOURCE_NUMBER.finditer(text):
        tok = m.group(0)
        # A bare small integer is a count or an index, not a tolerance. Keeping
        # them would match every loop bound in the program and drown the signal.
        if re.fullmatch(r"[+-]?\d+", tok) and abs(int(tok)) < 100:
            continue
        norm = _normalise_number(tok)
        if norm not in numbers:
            numbers.append(norm)

    return {"names": names, "numbers": numbers}


def _normalise_number(tok: str) -> str:
    """Canonical form so ``1.0E-8`` and ``1.0e-08`` compare equal.

    An integer stays an integer: ``5000`` must not become ``5000.0``, because
    the source will contain ``5000`` and the two would never match.
    """
    t = tok.replace("D", "E").replace("d", "e")
    if re.fullmatch(r"[+-]?\d+", t):
        return str(int(t))
    try:
        value = float(t)
    except ValueError:
        return t
    # repr() gives the shortest round-tripping form, which is what the source
    # will contain if it contains the same constant.
    return repr(value)


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


class _SourceCache:
    """Per-trace cache of file text and routine boundaries.

    Reading a file once per routine made the trace quadratic in file size: a
    file with twenty routines was read twenty times. The cache is an object
    rather than module state so two traces cannot see each other's files, and
    so a test cannot leak a stale entry into the next one.
    """

    def __init__(self, graph: callgraph.CallGraph) -> None:
        self._lines: dict[pathlib.Path, list[str]] = {}
        #: file -> routines in it, sorted by line
        self._by_file: dict[pathlib.Path, list[callgraph.Node]] = {}
        for node in graph.nodes.values():
            self._by_file.setdefault(node.file, []).append(node)
        for nodes in self._by_file.values():
            nodes.sort(key=lambda n: n.line)

    def lines(self, path: pathlib.Path) -> list[str]:
        if path not in self._lines:
            try:
                self._lines[path] = path.read_text(
                    errors="replace").splitlines()
            except OSError:
                self._lines[path] = []
        return self._lines[path]

    def text_of(self, node: callgraph.Node) -> str:
        """The routine's own source, from its header to the next routine.

        Reading the whole file would credit every routine in it with every
        token in it, which makes a file with ten routines look like ten
        equally good candidates. The slice is bounded by the next routine's
        line in the same file, or by the end of the file.
        """
        lines = self.lines(node.file)
        if not lines:
            return ""
        start = max(node.line - 1, 0)
        end = len(lines)
        for other in self._by_file.get(node.file, ()):
            if other.line > node.line:
                end = min(end, other.line - 1)
                break
        return "\n".join(lines[start:end])


def _source_text(node: callgraph.Node) -> str:
    """The routine's own source, without a cache.

    Kept for callers that have one node and no graph. The trace itself uses
    :class:`_SourceCache`, which reads each file once.
    """
    try:
        lines = node.file.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    start = max(node.line - 1, 0)
    return "\n".join(lines[start:])


def _reads_input(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _INPUT_MARKERS)


def trace(graph: callgraph.CallGraph, input_path: pathlib.Path,
          *, limit: int = 20, weights: Weights | None = None) -> TraceResult:
    """Rank the routines in *graph* by how well they explain *input_path*.

    *weights* defaults to the built-in values; pass ``Weights(cfg["graph"]
    ["weights"])`` to use a project's own tuning.
    """
    w = weights or Weights()
    input_path = pathlib.Path(input_path)
    if not input_path.is_file():
        raise TraceError(f"no such input file: {input_path}")

    tokens = read_tokens(input_path)
    result = TraceResult(input_path)
    result.tokens = tokens

    if not tokens["names"] and not tokens["numbers"]:
        result.notes.append(
            "the input file contains no names or distinctive numbers; "
            "nothing to match against")
        return result

    cache = _SourceCache(graph)

    name_set = {n.lower() for n in tokens["names"]}
    number_set = set(tokens["numbers"])

    candidates: dict[str, Candidate] = {}

    def cand(key: str) -> Candidate:
        if key not in candidates:
            candidates[key] = Candidate(key, graph.nodes[key])
        return candidates[key]

    for key, node in graph.nodes.items():
        text = cache.text_of(node)
        low_text = text.lower()

        # 1. The routine's own name appears in the input.
        if node.name.lower() in name_set:
            cand(key).add("name", f"input names {node.name}", w.name)

        # 2. A number in the input appears in the routine. Compared as parsed
        #    values, not as text: the input says 1.0e-8 and the source says
        #    1.0E-8, and those are the same constant.
        if number_set & _numbers_in(text):
            cand(key).add("number", "input constant appears here", w.number)

        # 3. A name from the input appears in the routine's source. This is
        #    what catches a variable the input sets, e.g. TENSION. A name that
        #    is only a callee is not evidence about this routine's arithmetic:
        #    "MAIN calls SPLINE" must not make MAIN look like it uses SPLINE as
        #    a variable, or the caller outranks the routine the input names.
        callee_names = {c.lower() for c in node.calls}
        for name in tokens["names"]:
            low = name.lower()
            if low == node.name.lower() or low in callee_names:
                continue
            if re.search(r"\b" + re.escape(name) + r"\b", text, re.I):
                cand(key).add("variable", f"input name {name} used here",
                              w.name * 0.6)
                break

        # 4. The routine reads input, so it is where the values enter.
        if _reads_input(low_text):
            cand(key).add("reads", "reads external input", w.reads_input)

    # 5. "Source is available" is a modifier, not evidence. Every routine in
    #    the graph has source by definition, so scoring it on its own would
    #    make every routine a candidate and the ranking meaningless. It is
    #    added only to a routine that already matched something, where it
    #    breaks a tie in favour of the one that can actually be edited.
    for c in candidates.values():
        if not c.node.external:
            c.add("defined", "source is available", w.defined_here)

    # 6. Association: a caller or callee of a strong candidate is a candidate.
    #    Done in a second pass so the first pass's scores are final.
    strong = [c for c in candidates.values() if c.score >= w.name]
    for c in strong:
        for caller_key in c.node.callers:
            if caller_key in graph.nodes:
                cand(caller_key).add(
                    "caller", f"calls {c.node.name}", w.caller)
        for edge in graph.edges:
            if edge.src != c.key:
                continue
            for t in edge.targets:
                cand(t).add("callee", f"called by {c.node.name}", w.callee)

    # 7. Data path: the wrong number enters where the input is read and travels
    #    along the calls. When the input file is bare numbers -- no names to
    #    match -- this is the only evidence there is, and without it every
    #    routine scores the same and the ranking is alphabetical noise.
    readers = [k for k, n in graph.nodes.items()
               if _reads_input(cache.text_of(n))]
    if readers:
        distance = _distances_from(graph, readers)
        for key, d in distance.items():
            if key not in graph.nodes:
                continue
            # d == 0 is the reader itself: the input is parsed there, so a
            # misread value is most likely to be introduced there. It gets the
            # full weight, and everything downstream decays from it.
            weight = w.on_path * (w.path_decay ** d)
            if weight < 0.2:
                continue
            where = ("parses the input" if d == 0
                     else f"{d} call(s) from the input reader")
            cand(key).add("path", where, weight)

    ranked = sorted(candidates.values(),
                    key=lambda c: (-c.score, c.node.name.lower()))
    result.candidates = ranked[:limit]
    return result


def _distances_from(graph: callgraph.CallGraph,
                    starts: list[str]) -> dict[str, int]:
    """Breadth-first distance from any of *starts*, following calls forward.

    ``deque`` rather than a list: ``list.pop(0)`` is O(n), which turns a wide
    graph into quadratic work for no reason.
    """
    dist: dict[str, int] = {}
    queue: deque[tuple[str, int]] = deque((s, 0) for s in starts)
    while queue:
        key, d = queue.popleft()
        if key in dist or key not in graph.nodes:
            continue
        dist[key] = d
        for edge in graph.edges:
            if edge.src == key:
                for t in edge.targets:
                    if t not in dist:
                        queue.append((t, d + 1))
    return dist


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render(result: TraceResult, *, show: int = 10) -> str:
    """A human-readable ranking, with the reason for each entry."""
    lines = [f"input {result.input_path}"]
    lines.append(f"  names   : {len(result.tokens['names'])}")
    lines.append(f"  numbers : {len(result.tokens['numbers'])}")
    for note in result.notes:
        lines.append(f"  note    : {note}")

    if not result.candidates:
        lines.append("")
        lines.append("no routine in the graph matches this input.")
        lines.append("  the input may be read by a library that is not in the "
                     "graph;")
        lines.append("  add its source tree with --also DIR and try again.")
        return "\n".join(lines)

    lines.append("")
    lines.append(f"{'score':>6}  {'routine':<24} {'file':<28} why")
    lines.append("-" * 100)
    for c in result.top(show):
        node = c.node
        where = f"{node.file.name}:{node.line}"
        why = "; ".join(e.detail for e in c.evidence[:3])
        lines.append(f"{c.score:6.1f}  {node.name[:24]:<24} {where[:28]:<28} "
                     f"{why}")

    files = result.files(show)
    if files:
        lines.append("")
        lines.append("files to look at, best first:")
        for f in files:
            lines.append(f"  {f}")
    return "\n".join(lines)


def as_dict(result: TraceResult, *, show: int = 10) -> dict:
    """JSON/YAML-friendly form of a trace result."""
    return {
        "input": str(result.input_path),
        "tokens": {
            "names": result.tokens["names"][:50],
            "numbers": result.tokens["numbers"][:50],
        },
        "notes": result.notes,
        "candidates": [
            {
                "routine": c.node.name,
                "language": c.node.lang,
                "file": str(c.node.file),
                "line": c.node.line,
                "repo": c.node.repo,
                "score": round(c.score, 2),
                "evidence": [
                    {"kind": e.kind, "detail": e.detail,
                     "weight": round(e.weight, 2)}
                    for e in c.evidence
                ],
            }
            for c in result.top(show)
        ],
        "files": [str(f) for f in result.files(show)],
    }
