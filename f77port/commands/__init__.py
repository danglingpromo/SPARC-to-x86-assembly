"""Subcommand implementations, one module per command.

Each module exposes:

* ``register(sub)`` -- add its parser to the ``add_subparsers`` object and
  return nothing;
* ``run(args)`` -- the handler, returning an exit code.

Adding a command is one new module plus one entry in :data:`COMMANDS`. The
parser in ``f77port.cli`` never changes.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

from .. import __version__, config as config_mod, flags as flags_mod

PROG = "f77port"


class Formatter(argparse.RawDescriptionHelpFormatter):
    """Help formatter that keeps the author's line breaks."""


def read(path: str) -> str:
    return pathlib.Path(path).read_text(errors="replace")


def resolve_config(args: argparse.Namespace) -> dict | None:
    """Resolve the project config from CLI / env / file / prompt.

    On success attaches ``args._config`` and returns it; on failure prints an
    error and returns None.
    """
    explicit: list[str] = list(getattr(args, "sun_flags", None) or [])
    for extra in getattr(args, "flag_string", None) or []:
        for tok in extra.replace(",", " ").split():
            if tok:
                explicit.append(tok)
    # legacy --sun-flags on `pair`
    for extra in getattr(args, "pair_sun_flags", None) or []:
        explicit.append(extra)

    try:
        # interactive=None lets config.resolve consult sys.stdin.isatty().
        # Forcing True here (the old behaviour when --no-prompt was absent)
        # made every command prompt even when stdin was not a terminal, so
        # ``input()`` raised EOFError or, worse, blocked on a real one.
        interactive = False if getattr(args, "no_prompt", False) else None
        cfg, source = config_mod.resolve(
            explicit_flags=explicit or None,
            preset=getattr(args, "preset", None),
            interactive=interactive,
            config_path=getattr(args, "config", None),
        )
    except config_mod.ConfigError as exc:
        print(f"{PROG}: configuration error: {exc}", file=sys.stderr)
        print(f"hint: run '{PROG} init' or '{PROG} --help'", file=sys.stderr)
        return None

    if getattr(args, "verbose", False):
        print(f"{PROG}: sun flags from {source}: "
              f"{' '.join(cfg['sun_flags'])}", file=sys.stderr)
    args._config = cfg  # type: ignore[attr-defined]
    args._config_source = source  # type: ignore[attr-defined]
    return cfg


def add_sun_source_opts(sp: argparse.ArgumentParser, *, long_form: bool) -> None:
    """Options controlling how the Sun f77 flags are obtained."""
    sp.add_argument("--sun", dest="flag_string", action="append", metavar="FLAGS",
                    help='Sun f77 flags as one quoted string, '
                         'e.g. --sun="-g -O -KPIC -DSYSV"')
    sp.add_argument("--preset", metavar="NAME",
                    help=f"use a known preset ({', '.join(config_mod.PRESETS)})")
    sp.add_argument("--config", metavar="FILE",
                    help=f"read settings from FILE instead of auto-finding "
                         f"{config_mod.CONFIG_NAME}")
    sp.add_argument("--no-prompt", action="store_true",
                    help="never prompt interactively; fail instead")


def stem_of(src) -> str:
    """Strip a set suffix: ``foo.sparc.f`` -> ``foo``.

    The driver and reference files are named from this, so ``analyze DIR NAME``
    and ``numeric DIR NAME`` agree on what NAME means.
    """
    name = src.name
    for suffix in (".sparc.f", ".sparc.F", ".f", ".F", ".for", ".f77"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return src.stem


#: Registry: subcommand name -> module. Import order is help order.
COMMANDS: dict[str, object] = {}


def _load() -> None:
    """Import every command module and collect its registration."""
    from . import (analyze, build_lib, compare, decode, dialect, doctor,
                   explain, flags, graph, improve, init, normalize, numeric,
                   pair, presets, trace, verify)
    for mod in (init, presets, explain, dialect, doctor, flags, compare,
                normalize, analyze, decode, pair, build_lib, numeric,
                improve, verify, graph, trace):
        COMMANDS[mod.NAME] = mod


_load()
