"""Build a call graph across a Fortran/C tree and the libraries it links.

The graph is the answer to "which source files could possibly affect this
program's output?". That question is asked when a numeric result is wrong and
the cause is somewhere in a chain of calls, possibly in a library the Makefile
links rather than in the program itself.

Three things make this harder than a name-to-name map:

**Name mangling.** Fortran is case-insensitive, so ``CALL SPLINE`` and
``subroutine spline`` are the same routine. C is case-sensitive, but a Fortran
caller reaching a C function goes through the compiler's mangling: ``g77`` and
``gfortran`` append an underscore, so ``CALL SPLINE`` lands on ``spline_``. Both
spellings are tried, and the edge records which one matched.

**Libraries.** A call to ``DGTSV`` is not in the tree; it is in LAPACK. The edge
is kept and marked external, because "your answer depends on LAPACK" is exactly
the fact a reader needs. When the Makefile names a library directory that
contains sources, those are scanned too, so a locally built ``libmath.a``
contributes its routines.

**Ambiguity.** Two files can define the same name. Rather than pick one, the
edge records every definition and the report says so. A wrong guess here sends
the reader to the wrong file, which is the failure mode this whole feature
exists to avoid.
"""

from __future__ import annotations

import pathlib
from collections import deque

from . import includes, mkparse, srcscan

#: How many files a single scan will read before giving up. A tree with more
#: than this is not a port candidate; it is a filesystem, and the tool should
#: say so rather than spend minutes reading it.
MAX_FILES = 20000

#: Directories never worth descending into.
SKIP_DIRS = frozenset({
    ".git", ".svn", ".hg", "CVS", "node_modules", "__pycache__", ".venv",
    "venv", ".tox", ".mypy_cache", ".pytest_cache", "build", "dist",
    ".eggs", "autom4te.cache",
})


class GraphError(RuntimeError):
    """The graph could not be built."""


class Node:
    """One routine in the graph."""

    __slots__ = ("key", "name", "lang", "file", "line", "calls", "callers",
                 "external", "signature", "repo")

    def __init__(self, key: str, routine: srcscan.Routine, repo: str) -> None:
        self.key = key
        self.name = routine.name
        self.lang = routine.lang
        self.file = routine.file
        self.line = routine.line
        self.calls: list[str] = []
        self.callers: list[str] = []
        self.external = not routine.defined
        self.signature = routine.signature
        self.repo = repo

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Node {self.key} {self.file.name}:{self.line}>"


class Edge:
    """A call from one routine to a name, and what that name resolved to."""

    __slots__ = ("src", "dst_name", "targets", "resolved")

    def __init__(self, src: str, dst_name: str) -> None:
        self.src = src
        self.dst_name = dst_name
        self.targets: list[str] = []
        self.resolved = False

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Edge {self.src} -> {self.dst_name} {self.targets}>"


class CallGraph:
    """Routines, the edges between them, and the files they came from."""

    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []
        self.files: list[pathlib.Path] = []
        self.repos: list[dict] = []
        self.notes: list[str] = []
        self.unresolved: list[str] = []
        #: name (lowercased) -> keys that define it
        self._by_name: dict[str, list[str]] = {}
        #: src -> targets, built lazily by :meth:`outgoing`.
        self._out: dict[str, list[str]] | None = None

    # -- construction ------------------------------------------------------

    def add_routine(self, routine: srcscan.Routine, repo: str) -> Node:
        key = _key_for(routine)
        existing = self.nodes.get(key)
        if existing is not None:
            # Same routine seen twice (a header and its source, or a file
            # reached through two include paths). Keep the first definition and
            # merge the calls, so nothing is lost.
            for c in routine.calls:
                if c not in existing.calls:
                    existing.calls.append(c)
            return existing
        node = Node(key, routine, repo)
        node.calls = list(routine.calls)
        self.nodes[key] = node
        self._by_name.setdefault(routine.name.lower(), []).append(key)
        return node

    def resolve(self) -> None:
        """Turn every recorded call name into edges to real nodes."""
        for node in self.nodes.values():
            for name in node.calls:
                edge = Edge(node.key, name)
                edge.targets = self._lookup(name)
                edge.resolved = bool(edge.targets)
                self.edges.append(edge)
                self._out = None  # the adjacency index is stale
                if not edge.resolved:
                    self.unresolved.append(f"{node.name} -> {name}")
                for t in edge.targets:
                    tgt = self.nodes[t]
                    if node.key not in tgt.callers:
                        tgt.callers.append(node.key)

    def _lookup(self, name: str) -> list[str]:
        """Find the definitions a call name could mean.

        Tried in order, first hit wins:

        1. the name as written (C is case-sensitive);
        2. lowercased (Fortran is case-insensitive);
        3. with a trailing underscore (Fortran calling C, g77/gfortran style);
        4. without a trailing underscore (C calling Fortran, same convention).

        Returning every match rather than the first keeps an ambiguous name
        visible instead of silently picking one.
        """
        candidates = [name, name.lower()]
        if name.endswith("_"):
            candidates.append(name[:-1])
            candidates.append(name[:-1].lower())
        else:
            candidates.append(name + "_")
            candidates.append(name.lower() + "_")

        for cand in candidates:
            hits = self._by_name.get(cand.lower())
            if hits:
                return list(hits)
        return []

    # -- queries -----------------------------------------------------------

    def roots(self) -> list[str]:
        """Routines nothing calls: a main program, or an entry point."""
        return [k for k, n in self.nodes.items() if not n.callers]

    def outgoing(self) -> dict[str, list[str]]:
        """``src -> targets``, built once and cached.

        Scanning the whole edge list per node is O(nodes x edges): at 8000
        routines and 24000 calls that was 3.4 seconds for one traversal. The
        index is invalidated whenever an edge is added, which only happens
        during :meth:`resolve`.
        """
        if self._out is None:
            out: dict[str, list[str]] = {}
            for edge in self.edges:
                if edge.targets:
                    out.setdefault(edge.src, []).extend(edge.targets)
            self._out = out
        return self._out

    def reachable_from(self, keys: list[str]) -> set[str]:
        """Every node reachable from *keys*, following calls forward."""
        out = self.outgoing()
        seen: set[str] = set()
        queue = deque(keys)
        while queue:
            k = queue.popleft()
            if k in seen or k not in self.nodes:
                continue
            seen.add(k)
            queue.extend(out.get(k, ()))
        return seen

    def callers_of(self, key: str) -> set[str]:
        """Every node that can reach *key*, following calls backward."""
        seen: set[str] = set()
        queue = deque([key])
        while queue:
            k = queue.popleft()
            if k in seen or k not in self.nodes:
                continue
            seen.add(k)
            queue.extend(self.nodes[k].callers)
        return seen

    def depth_of(self, key: str) -> int:
        """Shortest distance from any root to *key*, or -1 if unreachable.

        A graph that is entirely a cycle has no root, so every node would be
        unreachable and the answer would be -1 for all of them. That is
        technically true and practically useless, so a cycle is broken at its
        lowest-numbered node and that node is treated as a root.
        """
        roots = self.roots()
        if not roots and self.nodes:
            roots = [next(iter(self.nodes))]
        if key in roots:
            return 0
        # The target must not be pre-marked as seen: doing so stops the search
        # from ever enqueueing it, and every node below a root then reports -1.
        out = self.outgoing()
        seen: set[str] = set()
        queue = deque((r, 0) for r in roots)
        while queue:
            k, d = queue.popleft()
            if k == key:
                return d
            if k in seen:
                continue
            seen.add(k)
            for t in out.get(k, ()):
                if t not in seen:
                    queue.append((t, d + 1))
        return -1

    def stats(self) -> dict:
        defined = sum(1 for n in self.nodes.values() if not n.external)
        return {
            "routines": len(self.nodes),
            "defined": defined,
            "external": len(self.nodes) - defined,
            "edges": len(self.edges),
            "resolved_edges": sum(1 for e in self.edges if e.resolved),
            "files": len(self.files),
            "repos": len(self.repos),
        }


def _key_for(routine: srcscan.Routine) -> str:
    """A stable identity: language, file, name.

    The file is part of the key because two files may define the same name, and
    collapsing them would hide the ambiguity the report is supposed to show.
    """
    return f"{routine.lang}:{routine.file}:{routine.name}"


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def _walk_sources(root: pathlib.Path, limit: int) -> list[pathlib.Path]:
    """Every scannable source file under *root*, skipping build directories.

    Directories are visited by resolved path, so a symlink that points back up
    the tree cannot make the walk run forever. That is not hypothetical: a
    source tree with ``lib/current -> ..`` is common, and without this the walk
    would loop until the file limit was hit, reporting thousands of duplicates.
    """
    out: list[pathlib.Path] = []
    seen_dirs: set[pathlib.Path] = set()
    stack = [root]
    while stack and len(out) < limit:
        d = stack.pop()
        try:
            resolved = d.resolve()
        except OSError:
            continue
        if resolved in seen_dirs:
            continue
        seen_dirs.add(resolved)
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.is_dir():
                if p.name in SKIP_DIRS or p.name.startswith("."):
                    continue
                stack.append(p)
            elif p.is_file() and srcscan.language_of(p):
                out.append(p)
                if len(out) >= limit:
                    break
    return out


def _repo_entry(name: str, root: pathlib.Path, kind: str,
                plan: mkparse.BuildPlan | None) -> dict:
    # The root is recorded absolute. A relative path in the document is
    # meaningless once the file is read from another directory, and "graph ."
    # would otherwise write a root of "." that resolves to wherever the reader
    # happens to be.
    try:
        root = root.resolve()
    except OSError:
        pass
    # A name of "." or "" is not a name. The directory's own name is what a
    # reader recognises.
    if not name or name in (".", ".."):
        name = root.name or str(root)
    entry = {"name": name, "root": str(root), "kind": kind}
    if plan is not None:
        entry["makefile"] = str(plan.makefile)
        entry["sources"] = len(plan.sources)
        entry["libs"] = [str(p) for p in plan.libs]
        entry["lib_names"] = list(plan.lib_names)
        if plan.unresolved:
            entry["unresolved"] = list(plan.unresolved)
    return entry


def build(roots: list[pathlib.Path], *, follow_makefile: bool = True,
          extra_dirs: list[pathlib.Path] | None = None,
          limit: int = MAX_FILES) -> CallGraph:
    """Scan *roots* and everything their Makefiles link, returning the graph.

    Each root is a directory. If it holds a Makefile and *follow_makefile* is
    set, the Makefile decides which sources belong to the build, and any
    library directory it names is scanned as a second repo. That is what makes
    "the bug is in the linked library" reachable: without it, only the main
    tree would be in the graph.
    """
    graph = CallGraph()
    seen_files: set[pathlib.Path] = set()
    scanned_dirs: set[pathlib.Path] = set()
    #: -I directories collected from every Makefile read so far. An INCLUDE
    #: that is not beside the file doing the including is found here.
    include_dirs: list[pathlib.Path] = []

    def resolver_for(directory: pathlib.Path) -> includes.Resolver:
        """A resolver that searches the file's own directory, then -I, then root."""
        return includes.Resolver(search_dirs=include_dirs, root=directory)

    def scan_dir(directory: pathlib.Path, repo: str,
                 only: list[pathlib.Path] | None = None) -> None:
        resolved = directory.resolve()
        if resolved in scanned_dirs:
            return
        scanned_dirs.add(resolved)
        files = only if only is not None else _walk_sources(directory, limit)
        resolver = resolver_for(directory)
        for f in files:
            rf = f.resolve()
            if rf in seen_files:
                continue
            seen_files.add(rf)
            try:
                result = srcscan.scan_file(rf, resolver=resolver)
            except OSError as exc:
                graph.notes.append(f"cannot read {rf}: {exc}")
                continue
            # One note per missing name, not per including file. A shared
            # header that is absent is absent for every file that includes it,
            # and repeating the warning once per file buries the rest of the
            # report.
            for name, including in resolver.missing:
                note = f"unresolved include {name!r} (first seen in {including.name})"
                if not any(n.startswith(f"unresolved include {name!r}")
                           for n in graph.notes):
                    graph.notes.append(note)
            graph.files.append(rf)
            for note in result.notes:
                graph.notes.append(note)
            for routine in result.routines:
                graph.add_routine(routine, repo)

    for root in roots:
        root = pathlib.Path(root)
        if not root.is_dir():
            raise GraphError(f"not a directory: {root}")

        plan = None
        if follow_makefile:
            mf = mkparse.find_makefile(root)
            if mf is not None:
                try:
                    plan = mkparse.read_makefile(mf)
                except mkparse.MakeError as exc:
                    graph.notes.append(f"{mf}: {exc}")

        # -I directories are collected before any file is scanned, so an
        # INCLUDE in the first file already resolves against them.
        if plan is not None:
            for d in plan.include_dirs:
                p = pathlib.Path(d)
                if p.is_dir() and p not in include_dirs:
                    include_dirs.append(p)

        graph.repos.append(_repo_entry(root.name or str(root), root,
                                       "makefile" if plan else "tree", plan))

        if plan is not None:
            # The Makefile's notes are reported whether or not it produced a
            # source list. A Makefile whose sources are computed by a shell
            # command yields no sources *and* the reason why, and dropping the
            # reason leaves the reader with an empty graph and no explanation.
            for note in plan.notes:
                graph.notes.append(f"{mf.name}: {note}")
            for u in plan.unresolved:
                graph.notes.append(f"{mf.name}: unresolved {u}")

        if plan is not None and plan.sources:
            # The Makefile's own source list is authoritative: it is what the
            # build actually compiles, and a file it does not mention is not
            # part of the program.
            scan_dir(root, root.name or str(root), only=plan.sources)
            # Library directories named by -L, and library sources found in
            # the tree, are separate repos so the report can say where a
            # routine came from.
            for libdir in plan.lib_dirs:
                # add_lib_dir resolved this against the Makefile that wrote
                # it, so it is already absolute.
                p = pathlib.Path(libdir)
                if p.is_dir():
                    graph.repos.append(_repo_entry(p.name, p, "libdir", None))
                    scan_dir(p, p.name)
            for lib in plan.libs:
                parent = lib.parent
                if parent.resolve() != root.resolve() and parent.is_dir():
                    graph.repos.append(
                        _repo_entry(parent.name, parent, "lib", None))
                    scan_dir(parent, parent.name)
        elif plan is not None and plan.submakefiles:
            # A top-level Makefile that only recurses has no sources of its
            # own. Walking the tree here would scan every subdirectory as one
            # flat repo, which loses the per-library attribution and can pick
            # up files the build never compiles. The sub-makes are the build.
            pass
        else:
            scan_dir(root, root.name or str(root))

        # A sub-make is a separate build with its own root, so it is scanned
        # as its own repo. This is what makes a project laid out as `main/`,
        # `liba/`, `libb/` with a top-level Makefile that only recurses
        # reachable at all: without it the graph held one routine and every
        # call into the libraries was unresolved.
        #
        # Deliberately outside the `plan.sources` branch: a Makefile whose
        # only job is `$(MAKE) -C main` has no sources, and nesting this
        # inside that branch meant the recursion was never followed.
        for sub_mf in (plan.submakefiles if plan is not None else []):
            sub_root = sub_mf.parent
            if sub_root.resolve() == root.resolve():
                continue
            try:
                sub_plan = mkparse.read_makefile(sub_mf)
            except mkparse.MakeError as exc:  # pragma: no cover - TOCTOU
                # Both paths that record a sub-makefile read it first, so this
                # can only fire if the file disappears between the two reads.
                # Kept because a vanished file must not abort the whole scan.
                graph.notes.append(f"{sub_mf}: {exc}")
                continue
            for d in sub_plan.include_dirs:
                p = pathlib.Path(d)
                if p.is_dir() and p not in include_dirs:
                    include_dirs.append(p)
            graph.repos.append(
                _repo_entry(sub_root.name, sub_root, "submake", sub_plan))
            if sub_plan.sources:
                scan_dir(sub_root, sub_root.name, only=sub_plan.sources)
            else:
                scan_dir(sub_root, sub_root.name)
            # The sub-make's own -L directories are where its libraries live.
            # `main/Makefile` linking `-L../liba -la` is the normal layout, and
            # without this the library is a name with no routines behind it --
            # the exact "unresolved calls" symptom this feature exists to fix.
            for libdir in sub_plan.lib_dirs:
                # Already absolute: add_lib_dir resolved it against the
                # sub-make that wrote it.
                p = pathlib.Path(libdir)
                if p.is_dir():
                    graph.repos.append(_repo_entry(p.name, p, "libdir", None))
                    scan_dir(p, p.name)
            for lib in sub_plan.libs:
                parent = lib.parent
                if parent.resolve() != sub_root.resolve() and parent.is_dir():
                    graph.repos.append(
                        _repo_entry(parent.name, parent, "lib", None))
                    scan_dir(parent, parent.name)
            for note in sub_plan.notes:
                graph.notes.append(f"{sub_mf.name}: {note}")
            for u in sub_plan.unresolved:
                graph.notes.append(f"{sub_mf.name}: unresolved {u}")

    for extra in extra_dirs or []:
        extra = pathlib.Path(extra)
        if extra.is_dir():
            graph.repos.append(_repo_entry(extra.name, extra, "extra", None))
            scan_dir(extra, extra.name)

    graph.resolve()
    return graph
