"""Project configuration for f77port: remember the Sun f77 flags once.

The Sun WorkShop flag list cannot be guessed, so f77port resolves it in this
order (first hit wins):

1. explicit command line (``--sun=...`` / positional flags)
2. ``$F77PORT_SUN_FLAGS`` environment variable
3. ``.f77port.json`` in the current directory or any parent
4. interactive prompt (and the answer is saved to ``.f77port.json``)

The config file records everything the tool must not guess:

    {
      "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
      "sparc_mode": "v9",            # v8 | v8plus | v9
      "sparc_bits": 64,              # 32 | 64
      "compiler": "gfortran",
      "extra_compiler_flags": [],
      "graph": {                     # call-graph feature; all optional
        "max_files": 20000,
        "plotly_cdn": "https://cdn.plot.ly/plotly-2.27.0.min.js",
        "weights": {"name": 10.0, "number": 6.0, "caller": 3.0,
                    "callee": 2.0, "reads_input": 1.5,
                    "defined_here": 1.0, "on_path": 4.0,
                    "path_decay": 0.75}
      }
    }

The ``graph`` section is policy, not a domain fact, so it is overridable. The
language tables (Fortran intrinsics, C keywords, the Makefile grammar) stay in
code: a user editing those would be describing a different language.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys

from . import flags as flags_mod

CONFIG_NAME = ".f77port.json"
ENV_VAR = "F77PORT_SUN_FLAGS"

#: Known Sun WorkShop / Forte compiler presets.
PRESETS = {
    # Solaris 9 on UltraSPARC.  -xarch=v9 is what makes f77 emit 64-bit code;
    # without it the compiler targets 32-bit SPARC even on a v9 CPU.
    "solaris9": {
        "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV", "-xarch=v9"],
        "note": "Solaris 9 / UltraSPARC v9, Sun WorkShop f77 (64-bit)",
    },
    "solaris9-nopic": {
        "sun_flags": ["-g", "-O", "-DSYSV", "-xarch=v9"],
        "note": "Solaris 9 / UltraSPARC v9, static build",
    },
    "solaris9-debug": {
        "sun_flags": ["-g", "-O0", "-DSYSV", "-xarch=v9"],
        "note": "Solaris 9 / UltraSPARC v9, unoptimised",
    },
    "solaris9-32": {
        # No -xarch means 32-bit. This is the Solaris 9 f77 default and the
        # configuration the tool is normally pointed at: UltraSPARC v9 hardware
        # running 32-bit user code. Adding -xarch=v9 here would misrepresent the
        # reference and change every instruction in the listing.
        "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
        "note": "Solaris 9 default: no -xarch, so f77 emits 32-bit SPARC",
    },
    # SC4.2 predates Solaris 9; kept for builds carried forward unchanged.
    "sc42": {
        "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
        "note": "Sun WorkShop f77 SC4.2, default production build",
    },
    "sc42-nopic": {
        "sun_flags": ["-g", "-O", "-DSYSV"],
        "note": "same but without position-independent code (static build)",
    },
    "sc42-debug": {
        "sun_flags": ["-g", "-O0", "-DSYSV"],
        "note": "unoptimised debug build",
    },
}

#: What an unknown user is pointed at: 32-bit, like the real Solaris 9 build.
DEFAULT_PRESET = "solaris9-32"

SPARC_MODES = ("v8", "v8plus", "v9")

#: Defaults for the call-graph feature. These are policy, not domain facts, so
#: they are overridable from the config file. The language tables (intrinsics,
#: C keywords, Makefile grammar) stay in code: they are definitions, and a user
#: editing them would be describing a different language.
GRAPH_DEFAULTS = {
    # How many source files a scan will read before giving up. A tree larger
    # than this is not a port candidate.
    "max_files": 20000,
    # plotly.js location. An air-gapped machine points this at a local file
    # (or uses --plotly-js, which wins over this).
    "plotly_cdn": "https://cdn.plot.ly/plotly-2.27.0.min.js",
    # Trace ranking weights. The absolute values do not matter; the ordering
    # does. Exposed because a project may know better than the defaults --
    # e.g. a codebase where every routine reads input.
    "weights": {
        "name": 10.0,
        "number": 6.0,
        "caller": 3.0,
        "callee": 2.0,
        "reads_input": 1.5,
        "defined_here": 1.0,
        "on_path": 4.0,
        "path_decay": 0.75,
    },
}

MINIMAL_CONFIG = {
    "sun_flags": ["-g", "-O", "-KPIC", "-DSYSV"],
    "sparc_mode": "v8plus",
    "sparc_bits": 32,
    "compiler": "gfortran",
    "extra_compiler_flags": [],
    "graph": GRAPH_DEFAULTS,
}


class ConfigError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Locating / reading / writing
# ---------------------------------------------------------------------------


def find_config(start: pathlib.Path | str = ".") -> pathlib.Path | None:
    """Walk upwards from *start* looking for a ``.f77port.json``."""
    cur = pathlib.Path(start).resolve()
    for candidate in [cur, *cur.parents]:
        p = candidate / CONFIG_NAME
        if p.is_file():
            return p
    return None


def load_config(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be an object")
    return data


def save_config(path: pathlib.Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def validate(data: dict) -> dict:
    """Normalise + validate a config dict; raise ConfigError on bad values."""
    out = dict(MINIMAL_CONFIG)
    out.update(data)

    flags = out.get("sun_flags")
    if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
        raise ConfigError("sun_flags must be a list of strings")
    out["sun_flags"] = flags

    mode = out.get("sparc_mode")
    if mode not in SPARC_MODES:
        raise ConfigError(
            f"sparc_mode must be one of {', '.join(SPARC_MODES)} (got {mode!r})")

    # sparc_mode is authoritative for word size; v8 and v8plus are both 32-bit
    # (v8plus = 32-bit user code on a 64-bit kernel, so pointers are 32-bit).
    # Only reject an *explicit* contradictory sparc_bits; a default is overridden.
    implied_bits = 64 if mode == "v9" else 32
    if "sparc_bits" in data and data["sparc_bits"] != implied_bits:
        raise ConfigError(
            f"sparc_mode {mode!r} implies {implied_bits}-bit, "
            f"but sparc_bits is {data['sparc_bits']}")
    out["sparc_bits"] = implied_bits

    if not isinstance(out.get("compiler"), str):
        raise ConfigError("compiler must be a string")
    extra = out.get("extra_compiler_flags", [])
    if not isinstance(extra, list):
        raise ConfigError("extra_compiler_flags must be a list")
    out["extra_compiler_flags"] = [str(x) for x in extra]
    out["graph"] = _validate_graph(out.get("graph"))
    return out


def _validate_graph(raw: object) -> dict:
    """Merge a user's ``graph`` section over the defaults and check it.

    A partial section is normal -- a user who only wants a different plotly URL
    should not have to restate every weight. Unknown keys are rejected rather
    than ignored: a typo in a weight name would otherwise silently do nothing,
    and the ranking would be wrong with no diagnostic.
    """
    out = {
        "max_files": GRAPH_DEFAULTS["max_files"],
        "plotly_cdn": GRAPH_DEFAULTS["plotly_cdn"],
        "weights": dict(GRAPH_DEFAULTS["weights"]),
    }
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise ConfigError("graph must be an object")

    unknown = set(raw) - set(out)
    if unknown:
        raise ConfigError(
            f"graph: unknown key(s) {', '.join(sorted(unknown))}; "
            f"known: {', '.join(sorted(out))}")

    if "max_files" in raw:
        value = raw["max_files"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError("graph.max_files must be a positive integer")
        out["max_files"] = value

    if "plotly_cdn" in raw:
        value = raw["plotly_cdn"]
        if not isinstance(value, str) or not value.strip():
            raise ConfigError("graph.plotly_cdn must be a non-empty string")
        out["plotly_cdn"] = value

    if "weights" in raw:
        weights = raw["weights"]
        if not isinstance(weights, dict):
            raise ConfigError("graph.weights must be an object")
        unknown = set(weights) - set(out["weights"])
        if unknown:
            raise ConfigError(
                f"graph.weights: unknown key(s) {', '.join(sorted(unknown))}; "
                f"known: {', '.join(sorted(out['weights']))}")
        for key, value in weights.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ConfigError(f"graph.weights.{key} must be a number")
            if value < 0:
                raise ConfigError(f"graph.weights.{key} must not be negative")
            out["weights"][key] = float(value)
        # A decay of 1.0 or more means distance never reduces the score, so
        # every routine downstream of a reader ties. That is almost certainly
        # not what the user meant.
        if out["weights"]["path_decay"] > 1.0:
            raise ConfigError(
                "graph.weights.path_decay must be at most 1.0 "
                "(a larger value makes distance increase the score)")
    return out


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def _split_flags(text: str) -> list[str]:
    return [t for t in text.replace(",", " ").split() if t]


def _interactive_prompt(default_flags: list[str]) -> tuple[dict, list[str]]:
    """Ask the user for the Sun flags and the SPARC target. Returns (cfg, flags)."""
    print("", file=sys.stderr)
    print("=" * 72, file=sys.stderr)
    print("f77port needs to know how the SPARC reference was built.", file=sys.stderr)
    print("These are the flags passed to the Sun WorkShop f77 compiler that", file=sys.stderr)
    print("produced the .sparc.s file. They cannot be inferred from the text.", file=sys.stderr)
    print("=" * 72, file=sys.stderr)
    print("", file=sys.stderr)
    print("known presets:", file=sys.stderr)
    for name, preset in PRESETS.items():
        print(f"  {name:<10} {' '.join(preset['sun_flags'])}"
              f"   ({preset['note']})", file=sys.stderr)
    print("", file=sys.stderr)

    default = " ".join(default_flags)
    while True:
        raw = input(f"Sun f77 flags [{default}]: ").strip()
        if not raw:
            flags = list(default_flags)
            break
        if raw in PRESETS:
            flags = list(PRESETS[raw]["sun_flags"])
            print(f"  -> using preset {raw}: {' '.join(flags)}", file=sys.stderr)
            break
        flags = _split_flags(raw)
        if flags:
            break
        print("  please enter at least one flag, or a preset name", file=sys.stderr)

    while True:
        # No -xarch implies 32-bit: that is what Sun f77 emits by default, and
        # the configuration this port targets.
        hint = flags_mod.translate(flags).sparc_mode or "v8plus"
        raw = input(f"SPARC target mode [{hint}] "
                    f"({' / '.join(SPARC_MODES)}): ").strip() or hint
        if raw in SPARC_MODES:
            mode = raw
            break
        print(f"  must be one of {', '.join(SPARC_MODES)}", file=sys.stderr)
    bits = 64 if mode == "v9" else 32

    cfg = {
        "sun_flags": flags,
        "sparc_mode": mode,
        "sparc_bits": bits,
        "compiler": "gfortran",
        "extra_compiler_flags": [],
    }
    return cfg, flags


def _with_arch_mode(cfg: dict, flags: list[str]) -> dict:
    """Let ``-xarch=`` in *flags* set ``sparc_mode`` when the user did not.

    ``-xarch=v9`` is the flag that makes Solaris 9 emit 64-bit UltraSPARC code,
    so it is better evidence of the reference's word size than a default.  An
    explicit ``sparc_mode`` in the config still wins.
    """
    if "sparc_mode" in cfg:
        return cfg
    mode = flags_mod.translate(flags).sparc_mode
    if mode is not None:
        cfg = dict(cfg)
        cfg["sparc_mode"] = mode
    return cfg


def resolve(explicit_flags: list[str] | None = None,
            cwd: pathlib.Path | str = ".",
            preset: str | None = None,
            interactive: bool | None = None,
            save: bool = True,
            config_path: pathlib.Path | str | None = None) -> tuple[dict, str]:
    """Resolve the project config. Returns ``(validated_config, source)``.

    ``source`` is a short human-readable description of where the flags came from.
    """
    if interactive is None:
        interactive = sys.stdin.isatty()

    # 0. explicit config file
    if config_path:
        p = pathlib.Path(config_path)
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        return validate(load_config(p)), str(p)

    # 1. explicit flags on the command line
    #
    # Explicit flags win over --preset. A preset is a convenience for "I do not
    # want to type the flags"; it must never silently override flags the user
    # did type. The old order checked the preset first, so
    #   --sun="-g -O2 -KPIC" --preset solaris9-32
    # quietly used the preset's -O and dropped the -O2, with no diagnostic.
    if explicit_flags:
        cfg = dict(MINIMAL_CONFIG)
        cfg["sun_flags"] = list(explicit_flags)
        return validate(_with_arch_mode(cfg, explicit_flags)), "command line"

    if preset:
        if preset not in PRESETS:
            raise ConfigError(
                f"unknown preset {preset!r}; known: {', '.join(PRESETS)}")
        cfg = dict(MINIMAL_CONFIG)
        cfg["sun_flags"] = list(PRESETS[preset]["sun_flags"])
        return validate(cfg), f"preset {preset}"

    # 2. environment
    env = os.environ.get(ENV_VAR)
    if env:
        cfg = dict(MINIMAL_CONFIG)
        cfg["sun_flags"] = _split_flags(env)
        return validate(_with_arch_mode(cfg, cfg["sun_flags"])), f"${ENV_VAR}"

    # 3. config file
    path = find_config(cwd)
    if path is not None:
        return validate(load_config(path)), str(path)

    # 4. interactive
    if not interactive:
        raise ConfigError(
            "no Sun f77 flags configured and stdin is not a terminal.\n"
            f"  Pass --sun=\"-g -O -KPIC -DSYSV\"\n"
            f"  or set ${ENV_VAR}\n"
            f"  or run 'f77port init' to create {CONFIG_NAME}\n"
            f"  or use --preset {DEFAULT_PRESET}")

    cfg, _ = _interactive_prompt(MINIMAL_CONFIG["sun_flags"])
    cfg = validate(cfg)
    if save:
        target = pathlib.Path(cwd).resolve() / CONFIG_NAME
        save_config(target, cfg)
        print(f"\nsaved -> {target}  (edit it any time; add to .gitignore)", file=sys.stderr)
    return cfg, "interactive (saved)"