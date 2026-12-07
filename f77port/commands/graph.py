"""``f77port graph`` -- map the call chains across a tree and its libraries."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .. import callgraph, plotgraph, yamlout
from . import PROG, Formatter

NAME = "graph"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "graph",
        help="map Fortran/C call chains across a tree and the libs it links",
        description="Read a source tree, follow its Makefile to the libraries "
                    "it links, and record every routine and every call "
                    "between them. Writes a YAML document an AI can read, a "
                    "plotly HTML page a person can look at, and a Mermaid "
                    "flowchart for pasting into a document. The point is to "
                    "answer 'which files could affect this program's output' "
                    "when the answer is not confined to the main tree.",
        epilog="""\
examples:
  # map one tree, following its Makefile into the libraries it links
  f77port graph ./src -o callgraph.yaml

  # map several trees as one program (a main tree plus a local library)
  f77port graph ./src ./libmath -o callgraph.yaml

  # add a tree the Makefile does not mention (a system lib built from source)
  f77port graph ./src --also /opt/lapack-src -o callgraph.yaml

  # no Makefile: scan every source file under the tree
  f77port graph ./src --no-makefile -o callgraph.yaml

  # a picture, and a flowchart for a document
  f77port graph ./src --html graph.html --mermaid graph.mmd

outputs:
  -o FILE        the YAML document (default callgraph.yaml)
  --html FILE    a self-contained plotly page
  --mermaid FILE a Mermaid flowchart
  --json         print the document as JSON on stdout instead
""",
        formatter_class=Formatter)
    sp.add_argument("roots", nargs="+", metavar="DIR",
                    help="source tree(s) to map; each is scanned, and its "
                         "Makefile decides which files belong to the build")
    sp.add_argument("-o", "--out", metavar="FILE", default="callgraph.yaml",
                    help="YAML document to write (default: callgraph.yaml)")
    sp.add_argument("--also", action="append", default=[], metavar="DIR",
                    help="extra tree to include even if no Makefile names it")
    sp.add_argument("--no-makefile", action="store_true",
                    help="ignore Makefiles and scan every source file")
    sp.add_argument("--html", metavar="FILE",
                    help="write a self-contained plotly page here")
    sp.add_argument("--mermaid", metavar="FILE",
                    help="write a Mermaid flowchart here")
    sp.add_argument("--mermaid-max-nodes", type=int, default=200, metavar="N",
                    help="cap the flowchart at N routines (default: 200); the "
                         "cap is noted in the file, and --html has no cap")
    sp.add_argument("--plotly-js", metavar="FILE",
                    help="inline this local plotly.min.js instead of the CDN "
                         "(for a machine with no network)")
    sp.add_argument("--json", action="store_true",
                    help="print the document as JSON on stdout")
    sp.add_argument("--limit", type=int, default=None, metavar="N",
                    help="stop after N source files (default: graph.max_files "
                         "from the config, or 20000)")
    sp.add_argument("--config", metavar="FILE",
                    help="read settings from FILE instead of auto-finding "
                         ".f77port.json")
    sp.add_argument("--digest", action="store_true",
                    help="print a short fingerprint of the graph and exit; "
                         "two machines that scanned the same tree print the "
                         "same line, so a difference can be compared without "
                         "moving the data")
    sp.set_defaults(func=run)


def document(graph: callgraph.CallGraph, roots: list[str]) -> dict:
    """The YAML/JSON document: meta, repos, routines, edges, gaps.

    Order matters. A reader -- person or AI -- wants to know what was scanned
    before it reads what was found, and wants the gaps last so they are not
    mistaken for the result.
    """
    stats = graph.stats()
    routines = []
    for key in sorted(graph.nodes, key=lambda k: (graph.nodes[k].file.name,
                                                  graph.nodes[k].line)):
        node = graph.nodes[key]
        routines.append({
            "name": node.name,
            "language": node.lang,
            "file": str(node.file),
            "line": node.line,
            "repo": node.repo,
            "defined": not node.external,
            "calls": list(node.calls),
            "called_by": [graph.nodes[c].name for c in node.callers
                          if c in graph.nodes],
            "signature": node.signature,
        })

    edges = []
    for edge in graph.edges:
        src = graph.nodes.get(edge.src)
        if src is None:
            continue
        edges.append({
            "from": src.name,
            "to": edge.dst_name,
            "resolved": edge.resolved,
            "targets": [graph.nodes[t].name for t in edge.targets
                        if t in graph.nodes],
        })

    return {
        "meta": {
            "tool": "f77port",
            "kind": "callgraph",
            "roots": roots,
            "stats": stats,
        },
        "repos": graph.repos,
        "routines": routines,
        "edges": edges,
        "unresolved": sorted(set(graph.unresolved)),
        "notes": graph.notes,
    }


def _graph_settings(args: argparse.Namespace) -> dict:
    """The ``graph`` section of the config, or the defaults.

    A missing or unreadable config is not an error here: ``graph`` does not
    need the Sun flags, so it must work in a directory that has never been
    through ``f77port init``. Only an explicitly named ``--config`` that cannot
    be read is fatal.
    """
    from .. import config as config_mod

    if getattr(args, "config", None):
        path = pathlib.Path(args.config)
        if not path.is_file():
            raise config_mod.ConfigError(f"config file not found: {path}")
        return config_mod.validate(
            config_mod.load_config(path))["graph"]
    found = config_mod.find_config(".")
    if found is None:
        return config_mod.validate({})["graph"]
    try:
        return config_mod.validate(config_mod.load_config(found))["graph"]
    except config_mod.ConfigError:
        # A broken config must not stop a read-only scan; the defaults are
        # still a useful answer, and the user is told.
        print(f"{PROG}: ignoring unreadable config {found}", file=sys.stderr)
        return config_mod.validate({})["graph"]


def digest(graph: callgraph.CallGraph) -> dict:
    """A fingerprint of the graph that does not depend on where it was built.

    Two machines that scanned the same tree must print the same line, so the
    absolute paths are dropped and only the file's name is kept. Everything is
    sorted, because directory iteration order is not stable across filesystems.

    The counts alone are not enough to tell "the same graph" from "a graph with
    the same size", so there is a hash of the whole structure as well. When the
    counts differ, the per-repo breakdown says which tree moved.
    """
    import hashlib

    routines = sorted(
        (n.name, n.file.name, n.lang, n.external,
         tuple(sorted(n.calls)))
        for n in graph.nodes.values())
    blob = "\n".join(
        f"{name}\t{file}\t{lang}\t{int(external)}\t{','.join(calls)}"
        for name, file, lang, external, calls in routines)
    stats = graph.stats()
    return {
        "routines": stats["routines"],
        "defined": stats["defined"],
        "external": stats["external"],
        "calls": stats["edges"],
        "resolved": stats["resolved_edges"],
        "unresolved": len(set(graph.unresolved)),
        "files": stats["files"],
        "repos": stats["repos"],
        "sha": hashlib.sha256(blob.encode()).hexdigest()[:16],
    }


def _print_digest(graph: callgraph.CallGraph) -> None:
    """One line, so it can be read off a screen and typed back."""
    d = digest(graph)
    print(f"routines={d['routines']} defined={d['defined']} "
          f"external={d['external']} calls={d['calls']} "
          f"resolved={d['resolved']} unresolved={d['unresolved']} "
          f"files={d['files']} repos={d['repos']} sha={d['sha']}")


def run(args: argparse.Namespace) -> int:
    """Build the graph, then write whichever outputs were asked for."""
    roots = [pathlib.Path(r) for r in args.roots]
    for r in roots:
        if not r.is_dir():
            print(f"{PROG}: not a directory: {r}", file=sys.stderr)
            return 2

    from .. import config as config_mod
    try:
        settings = _graph_settings(args)
    except config_mod.ConfigError as exc:
        print(f"{PROG}: configuration error: {exc}", file=sys.stderr)
        return 5

    limit = args.limit if args.limit is not None else settings["max_files"]

    try:
        graph = callgraph.build(
            roots,
            follow_makefile=not args.no_makefile,
            extra_dirs=[pathlib.Path(p) for p in args.also],
            limit=limit)
    except callgraph.GraphError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if not graph.nodes:
        print(f"{PROG}: no Fortran or C routines found under "
              f"{', '.join(args.roots)}", file=sys.stderr)
        print(f"hint: check the directory, or pass --no-makefile if the "
              f"Makefile's source list is computed by a shell command",
              file=sys.stderr)
        return 2

    # --digest is a diagnostic: it prints one line and writes nothing, so it
    # can be run on a machine whose files cannot be copied off.
    if args.digest:
        _print_digest(graph)
        return 0

    doc = document(graph, args.roots)

    if args.json:
        print(json.dumps(doc, indent=2))
    else:
        out = pathlib.Path(args.out)
        out.write_text(yamlout.dump(doc))
        print(f"wrote {out}")

    if args.html:
        try:
            p = plotgraph.write_html(
                graph, pathlib.Path(args.html),
                title=f"call graph: {', '.join(args.roots)}",
                plotly_js=(pathlib.Path(args.plotly_js)
                           if args.plotly_js else None),
                plotly_cdn=settings["plotly_cdn"])
        except plotgraph.PlotError as exc:
            print(f"{PROG}: {exc}", file=sys.stderr)
            return 2
        print(f"wrote {p}")

    if args.mermaid:
        p = pathlib.Path(args.mermaid)
        p.write_text(plotgraph.mermaid(graph,
                                       max_nodes=args.mermaid_max_nodes))
        print(f"wrote {p}")

    stats = graph.stats()
    # With --json the document is the whole of stdout, so the summary goes to
    # stderr. Mixing them makes the output unparseable, which defeats the point
    # of asking for JSON.
    stream = sys.stderr if args.json else sys.stdout
    print(f"routines : {stats['routines']} "
          f"({stats['defined']} defined, {stats['external']} external)",
          file=stream)
    print(f"calls    : {stats['edges']} "
          f"({stats['resolved_edges']} resolved)", file=stream)
    print(f"files    : {stats['files']} in {stats['repos']} repos",
          file=stream)
    # Per-repo counts. A total that moved between two runs says nothing about
    # which tree moved; this does, and it is the first thing to look at when
    # the numbers change.
    for entry in graph.repos:
        n = sum(1 for r in graph.nodes.values() if r.repo == entry["name"])
        if n:
            print(f"  {entry['name']:<24} {n:>6} routines  "
                  f"({entry['kind']})", file=stream)
    if graph.unresolved:
        print(f"unresolved calls: {len(set(graph.unresolved))} "
              f"(libraries, or trees not scanned)", file=stream)
    return 0
