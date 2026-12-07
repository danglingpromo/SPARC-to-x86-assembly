"""What is wrong with this graph, and which files to look at.

A fingerprint says "different". It cannot say why, and "why" is the only thing
that helps when the machine holding the tree cannot be reached. This module
turns the evidence the scan already collected -- Makefile notes, unresolved
includes, unresolved calls, repos that yielded no sources -- into a ranked list
of suspicions, each naming the files to open.

The rules are deliberately conservative. A diagnostic that cries wolf is worse
than none, because it sends the reader to the wrong file with confidence. Every
finding here is something the scan *observed*, not something inferred from a
count being lower than expected: the tool has no idea what the right count is.
"""

from __future__ import annotations

import collections
import pathlib

from . import callgraph, shortcode

#: How many examples of each kind to name. A list of 400 unresolved calls is
#: not a diagnosis; the first few are, and the count says how many more.
EXAMPLES = 5

#: A repo whose Makefile claimed sources but yielded no routines is suspicious
#: on its own. This is the threshold for "claimed a lot", so a one-file
#: Makefile that legitimately produced nothing is not reported.
MANY_SOURCES = 3


class Finding:
    """One suspicion, with the evidence and the files to open."""

    __slots__ = ("kind", "severity", "summary", "evidence", "files")

    def __init__(self, kind: str, severity: str, summary: str,
                 evidence: list[str], files: list[str]) -> None:
        self.kind = kind
        self.severity = severity
        self.summary = summary
        self.evidence = evidence
        self.files = files

    def as_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity,
                "summary": self.summary, "evidence": self.evidence,
                "files": self.files}


def _note_kind(note: str) -> str:
    """Bucket a Makefile note by what it means for the scan.

    The notes are free text written where the problem was found, so they are
    matched on their leading phrase. An unrecognised note is still reported --
    silently dropping one would hide the very thing it was written to say.
    """
    low = note.lower()
    if "sub-make directory not found" in low:
        return "submake-missing"
    if "sub-make has no makefile" in low:
        return "submake-missing"
    if "source not found" in low:
        return "source-missing"
    if "include not found" in low:
        return "include-missing"
    if "unresolved include" in low:
        return "include-missing"
    if "cannot read" in low:
        return "unreadable"
    if "include cycle" in low or "nesting too deep" in low:
        return "include-cycle"
    if "unresolved" in low:
        return "makefile-computed"
    return "other"


#: What each bucket means, in the reader's terms, and how bad it is.
_KINDS = {
    "submake-missing": (
        "high",
        "a recursive make names a directory that was not found, so that "
        "library was never scanned"),
    "source-missing": (
        "high",
        "the Makefile lists a source file that does not exist, so the "
        "routine it defines is missing from the graph"),
    "include-missing": (
        "high",
        "an INCLUDE resolved nowhere, so any CALL inside it is missing"),
    "unreadable": (
        "medium",
        "a file could not be read, so its routines are missing"),
    "include-cycle": (
        "medium",
        "an include chain loops, so part of it was read once and not again"),
    "makefile-computed": (
        "medium",
        "the Makefile computes a value with a shell command or a function "
        "this reader does not run, so the source list may be incomplete"),
    "other": ("low", "the Makefile reported a problem"),
}


def _findings_from_notes(graph: callgraph.CallGraph) -> list[Finding]:
    """Group the scan's own notes into suspicions."""
    buckets: dict[str, list[str]] = collections.defaultdict(list)
    for note in graph.notes:
        buckets[_note_kind(note)].append(note)

    out: list[Finding] = []
    for kind, notes in buckets.items():
        severity, meaning = _KINDS[kind]
        out.append(Finding(
            kind=kind,
            severity=severity,
            summary=f"{len(notes)} x {meaning}",
            evidence=notes[:EXAMPLES],
            files=_files_in(notes)))
    return out


def _files_in(notes: list[str]) -> list[str]:
    """The file names mentioned in *notes*, deduplicated, in order."""
    seen: list[str] = []
    for note in notes:
        for token in note.replace(":", " ").split():
            name = token.strip("'\"(),")
            if "." in name and "/" in name:
                base = pathlib.Path(name).name
                if base not in seen:
                    seen.append(base)
    return seen[:EXAMPLES]


def _findings_from_repos(graph: callgraph.CallGraph) -> list[Finding]:
    """Repos whose Makefile claimed sources but produced no routines.

    This is the signature of the bug that made a whole library invisible: the
    Makefile was read, its source list was understood, and yet nothing was
    scanned from it. Either the paths did not resolve or the files were
    filtered out, and both are worth naming.
    """
    per_repo = collections.Counter(n.repo for n in graph.nodes.values())
    out: list[Finding] = []
    for entry in graph.repos:
        claimed = entry.get("sources", 0)
        got = per_repo.get(entry["name"], 0)
        if claimed >= MANY_SOURCES and got == 0:
            out.append(Finding(
                kind="repo-empty",
                severity="high",
                summary=(f"repo {entry['name']!r} lists {claimed} sources "
                         f"but produced no routines"),
                evidence=[f"kind={entry['kind']}",
                          f"root={entry['root']}",
                          f"makefile={entry.get('makefile', '?')}"],
                files=[pathlib.Path(entry.get("makefile", "")).name
                       or entry["name"]]))
    return out


def _findings_from_unresolved(graph: callgraph.CallGraph) -> list[Finding]:
    """Calls to names nothing defines, grouped by the name being called.

    A name called from many places and defined nowhere is either a library
    that was not scanned or a routine the scanner failed to see. The two are
    told apart by whether any repo was expected to provide it, which the
    reader can see from the repo list.
    """
    if not graph.unresolved:
        return []
    counts = collections.Counter(
        entry.split("->")[-1].strip() for entry in graph.unresolved)
    top = counts.most_common(EXAMPLES)
    callers: dict[str, list[str]] = collections.defaultdict(list)
    for entry in graph.unresolved:
        src, _, dst = entry.partition("->")
        callers[dst.strip()].append(src.strip())
    return [Finding(
        kind="unresolved-calls",
        severity="medium",
        summary=(f"{len(set(graph.unresolved))} calls to names nothing "
                 f"defines; the most-called are listed"),
        evidence=[f"{name} <- {', '.join(callers[name][:3])}"
                  for name, _ in top],
        files=sorted({pathlib.Path(c).name for name in callers
                      for c in callers[name]})[:EXAMPLES])]


def _findings_from_duplicates(graph: callgraph.CallGraph) -> list[Finding]:
    """One name defined in several files.

    Not an error -- a library may legitimately ship two builds of a routine --
    but it makes every call to that name ambiguous, and the graph resolves it
    to all of them. Worth naming when it happens, because it inflates the
    reachable set.
    """
    by_name: dict[str, list[str]] = collections.defaultdict(list)
    for node in graph.nodes.values():
        if not node.external:
            by_name[node.name.lower()].append(node.file.name)
    dupes = {n: f for n, f in by_name.items() if len(set(f)) > 1}
    if not dupes:
        return []
    return [Finding(
        kind="duplicate-definitions",
        severity="low",
        summary=(f"{len(dupes)} names are defined in more than one file, so "
                 f"calls to them resolve to all of them"),
        evidence=[f"{name}: {', '.join(sorted(set(files)))}"
                  for name, files in list(dupes.items())[:EXAMPLES]],
        files=sorted({f for files in dupes.values() for f in files})[:EXAMPLES])]


def _findings_from_scan(graph: callgraph.CallGraph) -> list[Finding]:
    """A scan that read almost nothing is itself the finding."""
    if not graph.files:
        return [Finding(
            kind="nothing-scanned", severity="high",
            summary="no source files were read at all",
            evidence=[f"repos={len(graph.repos)}"],
            files=[])]
    return []


def findings(graph: callgraph.CallGraph) -> list[Finding]:
    """Every suspicion, worst first.

    Ordered by severity and then by how many things it affects, so the first
    line of the report is the one worth reading.
    """
    order = {"high": 0, "medium": 1, "low": 2}
    out: list[Finding] = []
    out.extend(_findings_from_scan(graph))
    out.extend(_findings_from_repos(graph))
    out.extend(_findings_from_notes(graph))
    out.extend(_findings_from_unresolved(graph))
    out.extend(_findings_from_duplicates(graph))
    out.sort(key=lambda f: (order[f.severity], f.kind))
    return out


def code(graph: callgraph.CallGraph) -> str:
    """A short code for the *diagnosis*, not the graph.

    Two machines that hit the same problems print the same code even when
    their routine counts differ, which is what makes it useful: it says "we
    are failing the same way" without needing the numbers to agree.
    """
    parts = [f"{f.kind}:{f.severity}" for f in findings(graph)]
    return shortcode.code("\n".join(parts))


def report(graph: callgraph.CallGraph) -> dict:
    """The diagnosis as a document, for ``--json`` and for the YAML."""
    found = findings(graph)
    return {
        "code": code(graph),
        "findings": [f.as_dict() for f in found],
        "clean": not found,
    }
