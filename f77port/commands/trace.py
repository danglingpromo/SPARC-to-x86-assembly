"""``f77port trace`` -- from an input file to the files worth reading."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .. import callgraph, trace as trace_mod, yamlout
from . import PROG, Formatter

NAME = "trace"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "trace",
        help="rank the source files most likely to explain a wrong result",
        description="Take a program input file and the call graph of the "
                    "program, and rank the routines whose source could "
                    "plausibly consume that input. The input's names and "
                    "distinctive numbers are matched against each routine's "
                    "own source, and callers and callees of a strong match "
                    "are pulled in by association. The output is a ranked "
                    "list with a reason for each rank -- never a single "
                    "answer, because a single answer would be a guess.",
        epilog="""\
examples:
  # which files should I read, given this input?
  f77port trace ./src cases/run17.dat

  # reuse a graph built earlier instead of rescanning the tree
  f77port trace --graph callgraph.yaml cases/run17.dat

  # the input is read by a library the Makefile does not mention
  f77port trace ./src cases/run17.dat --also /opt/lapack-src

  # machine-readable, for feeding to an AI
  f77port trace ./src cases/run17.dat --json

  # write the ranking as YAML beside the graph
  f77port trace ./src cases/run17.dat -o trace.yaml

how the ranking works:
  name in input matches a routine      strongest
  number in input appears in the source
  name in input appears in the source
  caller or callee of a strong match
  routine reads external input
  source is available (not just referenced)
""",
        formatter_class=Formatter)
    sp.add_argument("roots", nargs="*", metavar="DIR",
                    help="source tree(s) to scan; omit when --graph is given")
    sp.add_argument("input", metavar="INPUT",
                    help="the program input file that produces the wrong "
                         "result")
    sp.add_argument("--graph", metavar="FILE",
                    help="read a call graph from this YAML document instead "
                         "of scanning the trees")
    sp.add_argument("--also", action="append", default=[], metavar="DIR",
                    help="extra tree to include even if no Makefile names it")
    sp.add_argument("--no-makefile", action="store_true",
                    help="ignore Makefiles and scan every source file")
    sp.add_argument("-n", "--show", type=int, default=10, metavar="N",
                    help="how many candidates to show (default 10)")
    sp.add_argument("-o", "--out", metavar="FILE",
                    help="write the ranking as YAML here")
    sp.add_argument("--json", action="store_true",
                    help="print the ranking as JSON on stdout")
    sp.add_argument("--files-only", action="store_true",
                    help="print just the file paths, one per line, for "
                         "piping into an editor or a script")
    sp.add_argument("--config", metavar="FILE",
                    help="read settings from FILE instead of auto-finding "
                         ".f77port.json")
    sp.set_defaults(func=run)


def _graph_from_document(path: pathlib.Path) -> callgraph.CallGraph:
    """Rebuild a graph from a YAML document written by ``f77port graph``.

    Only the fields the trace needs are read: routine name, file, line, and the
    call edges. The document is a report, not a serialisation format, so this
    is deliberately tolerant -- a missing field is skipped, not fatal.
    """
    from .. import yamlread

    doc = yamlread.load(path.read_text())
    if not isinstance(doc, dict) or doc.get("meta", {}).get("kind") != "callgraph":
        raise callgraph.GraphError(
            f"{path} is not a call graph document (no meta.kind: callgraph)")

    graph = callgraph.CallGraph()
    graph.repos = doc.get("repos") or []
    graph.notes = doc.get("notes") or []
    graph.unresolved = doc.get("unresolved") or []

    for entry in doc.get("routines") or []:
        try:
            file = pathlib.Path(entry["file"])
            routine = _routine_from_entry(entry, file)
        except (KeyError, TypeError):
            continue
        graph.add_routine(routine, entry.get("repo", ""))
        graph.files.append(file)

    for entry in doc.get("edges") or []:
        src_name = entry.get("from")
        dst = entry.get("to")
        if not src_name or not dst:
            continue
        for key, node in graph.nodes.items():
            if node.name == src_name:
                if dst not in node.calls:
                    node.calls.append(dst)
                break

    graph.resolve()
    return graph


def _routine_from_entry(entry: dict, file: pathlib.Path):
    from .. import srcscan

    routine = srcscan.Routine(
        name=entry["name"],
        lang=entry.get("language", "fortran"),
        file=file,
        line=int(entry.get("line", 1)),
        defined=bool(entry.get("defined", True)))
    routine.signature = entry.get("signature", "")
    for call in entry.get("calls") or []:
        routine.add_call(call)
    return routine


def _graph_settings(args: argparse.Namespace) -> dict:
    """The ``graph`` section of the config, or the defaults.

    A missing config is normal: ``trace`` does not need the Sun flags, so it
    must work in a directory that has never been through ``f77port init``.
    """
    from .. import config as config_mod

    if getattr(args, "config", None):
        path = pathlib.Path(args.config)
        if not path.is_file():
            raise config_mod.ConfigError(f"config file not found: {path}")
        return config_mod.validate(config_mod.load_config(path))["graph"]
    found = config_mod.find_config(".")
    if found is None:
        return config_mod.validate({})["graph"]
    try:
        return config_mod.validate(config_mod.load_config(found))["graph"]
    except config_mod.ConfigError:
        print(f"{PROG}: ignoring unreadable config {found}", file=sys.stderr)
        return config_mod.validate({})["graph"]


def run(args: argparse.Namespace) -> int:
    """Build or load the graph, rank the candidates, and report."""
    input_path = pathlib.Path(args.input)
    if not input_path.is_file():
        print(f"{PROG}: no such input file: {input_path}", file=sys.stderr)
        return 2

    from .. import config as config_mod
    try:
        settings = _graph_settings(args)
    except config_mod.ConfigError as exc:
        print(f"{PROG}: configuration error: {exc}", file=sys.stderr)
        return 5

    try:
        if args.graph:
            graph = _graph_from_document(pathlib.Path(args.graph))
        else:
            if not args.roots:
                print(f"{PROG}: give at least one DIR, or --graph FILE",
                      file=sys.stderr)
                return 2
            roots = [pathlib.Path(r) for r in args.roots]
            for r in roots:
                if not r.is_dir():
                    print(f"{PROG}: not a directory: {r}", file=sys.stderr)
                    return 2
            graph = callgraph.build(
                roots,
                follow_makefile=not args.no_makefile,
                extra_dirs=[pathlib.Path(p) for p in args.also],
                limit=settings["max_files"])
    except (callgraph.GraphError, OSError) as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if not graph.nodes:
        print(f"{PROG}: the graph is empty; nothing to rank", file=sys.stderr)
        return 2

    try:
        result = trace_mod.trace(
            graph, input_path, limit=max(args.show, 20),
            weights=trace_mod.Weights(settings["weights"]))
    except trace_mod.TraceError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 2

    if args.files_only:
        # One path per line and nothing else, so the output can be piped
        # straight into an editor: `f77port trace ... --files-only | xargs vim`.
        for f in result.files(args.show):
            print(f)
    elif args.json:
        print(json.dumps(trace_mod.as_dict(result, show=args.show), indent=2))
    else:
        print(trace_mod.render(result, show=args.show))

    if args.out:
        out = pathlib.Path(args.out)
        out.write_text(yamlout.dump(trace_mod.as_dict(result, show=args.show)))
        print(f"\nwrote {out}")

    return 0 if result.candidates else 2
