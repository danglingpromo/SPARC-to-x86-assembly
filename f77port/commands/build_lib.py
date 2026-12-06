"""``f77port build-lib`` -- build a .a, using verified asm where available."""

from __future__ import annotations

import argparse
import pathlib
import shutil
import subprocess
import sys

from .. import flags as flags_mod
from . import PROG, Formatter, add_sun_source_opts, resolve_config

NAME = "build-lib"


def register(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser(
        "build-lib",
        help="build a .a from a directory, using verified asm where available",
        description="Compile every Fortran/C source in a directory into a "
                    "single static library. A source is compiled from its "
                    "<stem>.new.x86.s when that verified assembly exists, and "
                    "from the Fortran otherwise, so the arithmetic that was "
                    "checked is the arithmetic that ships.",
        formatter_class=Formatter)
    sp.add_argument("directory", metavar="DIR",
                    help="directory holding the Fortran sources")
    sp.add_argument("--name", default="f77port",
                    help="library name without extension (default: f77port)")
    sp.add_argument("--output", metavar="FILE", help="exact .a path to write")
    sp.add_argument("--objdir", metavar="DIR",
                    help="where to put .o files (default: DIR/obj)")
    sp.add_argument("--asm-dir", metavar="DIR",
                    help="look for <stem>.new.x86.s here instead of beside "
                         "the source")
    add_sun_source_opts(sp, long_form=False)
    sp.add_argument("--compiler",
                    help="Fortran compiler (default from config/gfortran)")
    sp.add_argument("--extra", nargs="*", metavar="FLAG",
                    help="extra compiler flags for non-verified sources")
    sp.add_argument("--fast", action="store_true",
                    help="use the performance flag mapping")
    sp.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Build a static library from a directory of Fortran sources.

    Sources named ``*.f77port.f`` are treated as port targets: if a matching
    ``<stem>.new.x86.s`` sits next to them, that pre-verified assembly is
    assembled and used *instead of* recompiling the Fortran. Everything else is
    compiled normally. The result is a single ``.a``.

    This is the last mile of the port: the assembly the comparison tool signed
    off on becomes the object that ends up in the archive, with no manual
    splicing and no chance of the wrong object being picked up.
    """
    src_dir = pathlib.Path(args.directory)
    if not src_dir.is_dir():
        print(f"{PROG}: not a directory: {src_dir}", file=sys.stderr)
        return 2

    lib_name = args.name if args.name.startswith("lib") else "lib" + args.name
    if not lib_name.endswith(".a"):
        lib_name += ".a"
    lib_path = pathlib.Path(args.output or (src_dir / lib_name))

    cfg = resolve_config(args)
    if cfg is None:
        return 5
    compiler_name = args.compiler or cfg.get("compiler", "gfortran")
    compiler = shutil.which(compiler_name)
    if compiler is None:
        print(f"{PROG}: compiler not found: {compiler_name}", file=sys.stderr)
        return 1
    cc = shutil.which("gcc")
    ar = shutil.which("ar")
    if cc is None or ar is None:
        print(f"{PROG}: gcc and ar are required to build a library",
              file=sys.stderr)
        return 1

    tr = flags_mod.translate(cfg["sun_flags"], audit=not args.fast)
    extra = list(cfg.get("extra_compiler_flags") or [])
    extra.extend(args.extra or [])
    fflags = [*extra, *tr.gfortran_flags]

    # Skip the set's SPARC reference source. NAME.sparc.f is the same program as
    # NAME.f, kept so the analysis can see what was compiled on Solaris.
    # Compiling both puts two definitions of every symbol in the archive -- the
    # linker then refuses it as a duplicate, which is a confusing way to learn
    # the rule.
    for_f = sorted(p for p in src_dir.iterdir()
                   if p.suffix in (".f", ".f77", ".for", ".F")
                   and not p.name.endswith((".sparc.f", ".sparc.F")))
    for_c = sorted(p for p in src_dir.iterdir() if p.suffix == ".c")
    if not for_f and not for_c:
        print(f"{PROG}: no Fortran or C sources in {src_dir}", file=sys.stderr)
        return 2

    obj_dir = pathlib.Path(args.objdir or (src_dir / "obj"))
    obj_dir.mkdir(parents=True, exist_ok=True)

    objects: list[pathlib.Path] = []
    verified: list[str] = []
    plain: list[str] = []

    for src in for_f:
        stem = src.stem
        obj = obj_dir / (stem + ".o")
        norm_asm = args.asm_dir and pathlib.Path(args.asm_dir) / (stem + ".new.x86.s")
        if norm_asm is None or not norm_asm.exists():
            norm_asm = src.with_name(stem + ".new.x86.s")
        if norm_asm.exists():
            cmd = [cc, "-c", "-g", "-O1", str(norm_asm), "-o", str(obj)]
            what = f"verified asm {norm_asm.name}"
            verified.append(stem)
        else:
            cmd = [compiler, *fflags, "-c", str(src), "-o", str(obj)]
            what = "compiled (no verified asm)"
            plain.append(stem)
        if args.verbose:
            print("  " + " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"{PROG}: build failed for {src.name}", file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            return 1
        if proc.stderr.strip() and args.verbose:
            print(proc.stderr, file=sys.stderr)
        print(f"  {src.name:<28} -> {obj.name:<20} {what}")
        objects.append(obj)

    for src in for_c:
        obj = obj_dir / (src.stem + ".o")
        cmd = [cc, "-c", "-g", "-O1", str(src), "-o", str(obj)]
        if args.verbose:
            print("  " + " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"{PROG}: build failed for {src.name}", file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            return 1
        print(f"  {src.name:<28} -> {obj.name:<20} compiled (C)")
        objects.append(obj)

    if lib_path.exists():
        lib_path.unlink()
    proc = subprocess.run([ar, "rcs", str(lib_path), *map(str, objects)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        print(f"{PROG}: ar failed", file=sys.stderr)
        return 1

    print()
    print(f"library : {lib_path}")
    print(f"objects : {len(objects)}")
    if verified:
        print(f"verified: {', '.join(verified)}")
    if plain:
        print(f"plain   : {', '.join(plain)}  "
              f"(these did NOT come from verified assembly)")
    print()
    print(f"link with: {compiler} ... -L{lib_path.parent} -l{lib_path.stem[3:]}")
    return 0
