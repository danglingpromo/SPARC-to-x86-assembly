"""Resolve ``INCLUDE 'file'`` and ``#include "file"`` to real paths.

A Fortran 77 project keeps its global declarations in ``.inc`` files and its
shared prototypes in ``.h`` files, and both are included from many places. The
scanner has to read them, because a ``CALL`` written inside an include is a
call the program makes -- and a routine whose calls all live in an include
looked like a leaf, which is exactly the "unresolved calls" symptom.

Resolution order, which is what the compilers do:

1. the directory of the file doing the including;
2. every ``-I`` directory the Makefile names, in order;
3. the project root.

A name that resolves nowhere is recorded, not guessed at. A wrong guess here
would attach a call to the wrong routine, which is worse than a stated gap.

The module is deliberately separate from :mod:`f77port.srcscan`: the scanner
needs to know *what* to read, and the Makefile reader needs to know *where* to
look, and neither should own the other.
"""

from __future__ import annotations

import pathlib
import re

#: Suffixes that are included into another file rather than compiled alone.
#: A ``.inc`` is never a translation unit: scanning it standalone would invent
#: a routine for every declaration block and credit it with calls it does not
#: make.
INCLUDE_SUFFIXES = (".inc", ".INC", ".h", ".H", ".hpp", ".hh", ".def",
                    ".DEF", ".fi", ".fpp")

#: How deep an include chain may nest. A cycle is caught separately; this is
#: the backstop for a chain that is merely absurd.
MAX_INCLUDE_DEPTH = 24

#: ``INCLUDE 'file'`` / ``INCLUDE "file"``. Fortran 77 spells it either way,
#: and the statement may be indented into column 7.
_F_INCLUDE = re.compile(
    r"^\s*include\s+(?:'([^']+)'|\"([^\"]+)\")", re.I)

#: ``#include "file"`` and ``#include <file>``. Only the quoted form is
#: followed: an angle-bracket include is a system header, and reading
#: ``/usr/include/stdio.h`` would add thousands of routines that are not part
#: of the program.
_C_INCLUDE = re.compile(r'^\s*#\s*include\s+"([^"]+)"')


class Resolver:
    """Find included files, remembering what could not be found.

    One resolver is used per scan so the ``-I`` list is resolved once and the
    "not found" set is reported once, rather than once per including file.
    """

    def __init__(self, search_dirs: list[pathlib.Path] | None = None,
                 root: pathlib.Path | None = None) -> None:
        self.search_dirs = [pathlib.Path(d) for d in (search_dirs or [])]
        self.root = pathlib.Path(root) if root is not None else None
        #: Names that resolved nowhere, with the file that asked for them.
        self.missing: list[tuple[str, pathlib.Path]] = []
        #: Files that were read, so a cycle is detected rather than recursed.
        self._seen: set[pathlib.Path] = set()

    # -- resolution --------------------------------------------------------

    def candidates(self, name: str, including: pathlib.Path) -> list[pathlib.Path]:
        """Every place *name* could be, in the order a compiler would try."""
        p = pathlib.Path(name)
        if p.is_absolute():
            return [p]
        out = [including.parent / p]
        out.extend(d / p for d in self.search_dirs)
        if self.root is not None:
            out.append(self.root / p)
        return out

    def resolve(self, name: str, including: pathlib.Path) -> pathlib.Path | None:
        """The first existing candidate, or None."""
        for cand in self.candidates(name, including):
            try:
                if cand.is_file():
                    return cand.resolve()
            except OSError:
                continue
        return None

    def note_missing(self, name: str, including: pathlib.Path) -> None:
        entry = (name, including)
        if entry not in self.missing:
            self.missing.append(entry)

    # -- reading -----------------------------------------------------------

    def read(self, path: pathlib.Path, depth: int = 0) -> str:
        """Read *path*, inlining its own includes.

        The text is returned with the include statements replaced by the
        included file's contents, so the scanner sees one flat translation
        unit -- which is what the compiler sees.
        """
        path = pathlib.Path(path)
        if depth > MAX_INCLUDE_DEPTH:
            return ""
        try:
            resolved = path.resolve()
        except OSError:
            return ""
        if resolved in self._seen:
            # A cycle. Returning nothing is right: the compiler would reject
            # it, and recursing would not terminate.
            return ""
        self._seen.add(resolved)
        try:
            text = path.read_text(errors="replace")
        except OSError:
            return ""
        finally:
            self._seen.discard(resolved)
        return self.expand(text, path, depth)

    def expand(self, text: str, path: pathlib.Path, depth: int = 0) -> str:
        """Replace every include statement in *text* with its file's contents."""
        out: list[str] = []
        for line in text.splitlines():
            name = self.include_name(line)
            if name is None:
                out.append(line)
                continue
            target = self.resolve(name, path)
            if target is None:
                self.note_missing(name, path)
                # Keep the line as a comment so the scanner does not read the
                # include name as a statement.
                out.append("C     [unresolved include: " + name + "]")
                continue
            out.append(self.read(target, depth + 1))
        return "\n".join(out)

    @staticmethod
    def include_name(line: str) -> str | None:
        """The file named by an include statement, or None."""
        m = _F_INCLUDE.match(line)
        if m:
            return m.group(1) or m.group(2)
        m = _C_INCLUDE.match(line)
        if m:
            return m.group(1)
        return None
