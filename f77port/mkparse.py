"""Read a Makefile far enough to learn what the build actually links.

The question this answers is narrow and concrete: *given this program, which
source trees and which libraries went into it?* A full make implementation is
not needed and would be a liability -- it would have to run recipes, and running
a recipe on the target machine is exactly what the tool must not do.

So this is a static reader. It understands the parts of GNU make that decide
what gets compiled and linked:

* ``include`` / ``-include`` / ``sinclude``, recursively, with globs;
* ``VAR = ...``, ``VAR := ...``, ``VAR ?= ...``, ``VAR += ...``;
* ``$(VAR)``, ``${VAR}``, ``$(VAR:%.a=%.o)`` substitution references;
* ``$(wildcard ...)``, ``$(patsubst ...)``, ``$(addprefix ...)``,
  ``$(addsuffix ...)``, ``$(notdir ...)``, ``$(dir ...)``, ``$(basename ...)``,
  ``$(subst ...)``, ``$(shell ...)`` (deliberately *not* executed);
* rules, so ``prog: a.o b.o -lfoo`` yields the link line;
* ``-l``/``-L`` and bare ``libfoo.a`` / ``libfoo.so`` prerequisites.

Anything it cannot resolve is recorded in :attr:`BuildPlan.unresolved` rather
than guessed at. A wrong answer here sends the reader to the wrong file, which
is worse than saying "I could not tell".

``$(shell ...)`` is never executed. A Makefile that computes its source list
with ``$(shell find ...)`` is common, and running it would mean running
arbitrary commands from a file the tool was merely pointed at. The expression is
recorded as unresolved and the reader is told.
"""

from __future__ import annotations

import glob as globmod
import pathlib
import re

#: Assignment operators, longest first so ``:=`` is not read as ``=``.
#: A numeric name is legal: ``1 = old`` is how a ``$(call ...)`` body's
#: arguments are given defaults.
_ASSIGN = re.compile(r"^([A-Za-z_0-9][\w.-]*)\s*(::=|:=|\?=|\+=|!=|=)\s*(.*)$")

#: ``include foo.mk bar/*.mk`` and the silent variants.
_INCLUDE = re.compile(r"^(?:-?include|sinclude)\s+(.*)$")

#: A rule line: targets, colon, prerequisites. ``::`` is a double-colon rule.
_RULE = re.compile(r"^([^:=#]+?)\s*::?\s*(.*)$")

#: ``$(VAR:%.a=%.o)`` -- substitution reference, handled before plain $(VAR).
_SUBST_REF = re.compile(r"\$[({]([A-Za-z_][\w.-]*):([^=]*)=([^)}]*)[)}]")

#: ``$(func arg,arg)`` -- a make function call. The argument list is matched
#: by a balanced-paren scan, not by this regex, because an argument may itself
#: contain ``$(...)``: ``$(foreach d,a b,$(d)/x)`` has a ``)`` inside it.
_FUNC_HEAD = re.compile(r"\$[({]([a-z-]+)\s+")

#: ``$(VAR)`` / ``${VAR}`` -- a plain variable reference. A numeric name is
#: legal: ``$(1)`` is how a ``$(call ...)`` body refers to its arguments.
_VAR_REF = re.compile(r"\$[({]([A-Za-z_0-9][\w.-]*)[)}]")

#: ``$X`` -- a single-character variable, almost always ``$@``/``$<``/``$*``.
_SHORT_VAR = re.compile(r"\$([@<^*?%])")

#: Suffixes that mean "this prerequisite is a library we link against".
LIB_SUFFIXES = (".a", ".so", ".sl", ".dylib")

#: Suffixes that mean "this prerequisite is a source file".
SOURCE_SUFFIXES = (".f", ".F", ".for", ".f77", ".f90", ".f95", ".c", ".cc",
                   ".cpp", ".cxx", ".s", ".S")

#: How deep ``include`` may nest before we call it a cycle.
MAX_INCLUDE_DEPTH = 16


class MakeError(RuntimeError):
    """A Makefile could not be read at all."""


class BuildPlan:
    """What a Makefile says gets built, and from what.

    ``sources`` and ``libs`` are absolute paths where they could be resolved.
    ``unresolved`` holds the raw text of anything that could not be, so the
    report can say why a tree is missing instead of silently omitting it.
    """

    def __init__(self, makefile: pathlib.Path) -> None:
        self.makefile = makefile
        self.root = makefile.parent
        # MAKE is a built-in, not something the file assigns. Seeding it is
        # what lets a recipe's "$(MAKE) -C lib" be recognised as a sub-make;
        # without it the expansion is empty and the library is invisible.
        self.variables: dict[str, str] = {"MAKE": "make"}
        self.includes: list[pathlib.Path] = []
        self.targets: dict[str, list[str]] = {}
        self.sources: list[pathlib.Path] = []
        self.libs: list[pathlib.Path] = []
        self.lib_names: list[str] = []
        self.lib_dirs: list[str] = []
        #: ``-I`` directories, resolved against this Makefile's root. This is
        #: where a project keeps its ``.inc`` and ``.h`` files, so it is the
        #: authority on where the scanner should look for an include.
        self.include_dirs: list[str] = []
        #: Makefiles reached through ``$(MAKE) -C dir`` or a library
        #: prerequisite. They are *not* merged into ``sources``: a sub-make is
        #: a separate build with its own root, so its relative paths mean
        #: something different. The caller scans each as its own repo.
        self.submakefiles: list[pathlib.Path] = []
        self.unresolved: list[str] = []
        self.notes: list[str] = []

    # -- reporting ---------------------------------------------------------

    def add_source(self, p: pathlib.Path) -> None:
        if p not in self.sources:
            self.sources.append(p)

    def add_lib(self, p: pathlib.Path) -> None:
        if p not in self.libs:
            self.libs.append(p)

    def add_lib_name(self, name: str) -> None:
        if name not in self.lib_names:
            self.lib_names.append(name)

    def add_lib_dir(self, directory: str) -> None:
        """Record a ``-L`` directory, resolved against this Makefile's root.

        A relative ``-L`` is relative to the Makefile that wrote it. Storing it
        verbatim meant ``-L../liba`` in ``main/Makefile`` was later resolved
        against the top of the tree, where it points at nothing.
        """
        p = pathlib.Path(directory)
        if not p.is_absolute():
            p = self.root / p
        try:
            p = p.resolve()
        except OSError:
            pass
        text = str(p)
        if text not in self.lib_dirs:
            self.lib_dirs.append(text)

    def add_include_dir(self, directory: str) -> None:
        """Record an ``-I`` directory, resolved against this Makefile's root.

        A relative ``-I`` is relative to the Makefile that wrote it, for the
        same reason ``-L`` is: ``-I../include`` in ``main/Makefile`` means
        ``main/../include``, not ``<top>/../include``.
        """
        p = pathlib.Path(directory)
        if not p.is_absolute():
            p = self.root / p
        try:
            p = p.resolve()
        except OSError:
            pass
        text = str(p)
        if text not in self.include_dirs:
            self.include_dirs.append(text)

    def value(self, name: str) -> str:
        """The fully expanded value of *name*.

        ``variables`` holds what the file wrote, which for ``=`` is unexpanded
        text -- that is what make does, and it is what lets a ``$(call ...)``
        body keep its ``$(1)`` until the call binds it. Anything that wants the
        value as make would see it goes through here.
        """
        return expand_vars(self.variables.get(name, ""), self)

    def expanded_variables(self) -> dict[str, str]:
        """Every variable, expanded. Used when harvesting source lists."""
        return {k: self.value(k) for k in self.variables}

    def describe(self) -> str:
        lines = [f"makefile {self.makefile}"]
        lines.append(f"  sources : {len(self.sources)}")
        lines.append(f"  libs    : {len(self.libs)}")
        if self.lib_names:
            lines.append(f"  -l      : {' '.join(self.lib_names)}")
        if self.includes:
            lines.append(f"  includes: {len(self.includes)}")
        if self.unresolved:
            lines.append(f"  unresolved: {len(self.unresolved)}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Variable expansion
# ---------------------------------------------------------------------------


def _split_args(text: str) -> list[str]:
    """Split a make function's argument list on top-level commas."""
    out: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in text:
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return out


def _apply_function(name: str, args: list[str], plan: BuildPlan,
                    depth: int) -> str:
    """Evaluate one make function. Unknown functions expand to nothing."""
    def expand(s: str) -> str:
        return expand_vars(s, plan, depth + 1)

    if name == "wildcard":
        hits: list[str] = []
        for pattern in expand(args[0] if args else "").split():
            base = plan.root / pattern if not pattern.startswith("/") else None
            if base is None:
                matches = globmod.glob(pattern)
            else:
                matches = [str(p) for p in plan.root.glob(pattern)]
            hits.extend(sorted(matches))
        return " ".join(hits)

    if name == "patsubst" and len(args) >= 3:
        pat, repl, text = expand(args[0]), expand(args[1]), expand(args[2])
        return " ".join(_patsubst(pat, repl, w) for w in text.split())

    if name == "subst" and len(args) >= 3:
        return expand(args[2]).replace(expand(args[0]), expand(args[1]))

    if name == "addprefix" and len(args) >= 2:
        pre = expand(args[0])
        return " ".join(pre + w for w in expand(args[1]).split())

    if name == "addsuffix" and len(args) >= 2:
        suf = expand(args[0])
        return " ".join(w + suf for w in expand(args[1]).split())

    if name == "notdir":
        return " ".join(pathlib.PurePath(w).name
                        for w in expand(args[0]).split())

    if name == "dir":
        return " ".join((str(pathlib.PurePath(w).parent) + "/")
                        if str(pathlib.PurePath(w).parent) != "."
                        else "./"
                        for w in expand(args[0]).split())

    if name == "basename":
        return " ".join(str(pathlib.PurePath(w).with_suffix(""))
                        for w in expand(args[0]).split())

    if name == "suffix":
        return " ".join(pathlib.PurePath(w).suffix
                        for w in expand(args[0]).split() if w)

    if name == "filter" and len(args) >= 2:
        pats = expand(args[0]).split()
        return " ".join(w for w in expand(args[1]).split()
                        if any(_glob_match(p, w) for p in pats))

    if name == "filter-out" and len(args) >= 2:
        pats = expand(args[0]).split()
        return " ".join(w for w in expand(args[1]).split()
                        if not any(_glob_match(p, w) for p in pats))

    if name == "strip":
        return " ".join(expand(args[0]).split())

    if name == "sort":
        return " ".join(sorted(set(expand(args[0]).split())))

    if name == "firstword":
        words = expand(args[0]).split()
        return words[0] if words else ""

    if name == "lastword":
        words = expand(args[0]).split()
        return words[-1] if words else ""

    if name == "word" and len(args) >= 2:
        try:
            idx = int(expand(args[0])) - 1
        except ValueError:
            return ""
        words = expand(args[1]).split()
        return words[idx] if 0 <= idx < len(words) else ""

    if name == "words":
        return str(len(expand(args[0]).split()))

    if name == "shell":
        # Never executed. Recorded so the report can say the source list is
        # incomplete rather than pretending the tree is empty.
        plan.unresolved.append(f"$(shell {args[0] if args else ''})")
        return ""

    if name == "foreach" and len(args) >= 3:
        var = expand(args[0]).strip()
        words = expand(args[1]).split()
        saved = plan.variables.get(var)
        out: list[str] = []
        for w in words:
            plan.variables[var] = w
            out.append(expand(args[2]))
        if saved is None:
            plan.variables.pop(var, None)
        else:
            plan.variables[var] = saved
        return " ".join(out)

    if name == "if" and args:
        cond = expand(args[0]).strip()
        if cond:
            return expand(args[1]) if len(args) > 1 else ""
        return expand(args[2]) if len(args) > 2 else ""

    if name == "call" and args:
        # $(call fn,args...) -- the function body is the variable's value, and
        # $(1), $(2), ... are bound to the arguments for the duration.
        fn = expand(args[0]).strip()
        body = plan.variables.get(fn, "")
        if not body:
            return ""
        saved = {str(i + 1): plan.variables.get(str(i + 1))
                 for i in range(len(args) - 1)}
        for i, arg in enumerate(args[1:], 1):
            plan.variables[str(i)] = expand(arg)
        try:
            return expand(body)
        finally:
            for key, old in saved.items():
                if old is None:
                    plan.variables.pop(key, None)
                else:
                    plan.variables[key] = old

    if name == "origin":
        return "file"
    if name == "value":
        return plan.variables.get(expand(args[0]).strip(), "")

    # Unknown function: leave the text alone so it shows up as unresolved
    # rather than vanishing.
    plan.unresolved.append(f"$({name} ...)")
    return ""


def _glob_match(pattern: str, word: str) -> bool:
    """Make's ``%`` wildcard, translated to a regex."""
    if "%" not in pattern:
        return pattern == word
    head, _, tail = pattern.partition("%")
    return (word.startswith(head) and word.endswith(tail)
            and len(word) >= len(head) + len(tail))


def _patsubst(pattern: str, repl: str, word: str) -> str:
    if "%" not in pattern:
        return repl if pattern == word else word
    head, _, tail = pattern.partition("%")
    if not (word.startswith(head) and word.endswith(tail)):
        return word
    stem = word[len(head):len(word) - len(tail) if tail else None]
    return repl.replace("%", stem, 1) if "%" in repl else repl


def _subst_ref(var_value: str, pat: str, repl: str) -> str:
    """``$(VAR:.f=.o)`` -- make's suffix substitution.

    This is ``$(patsubst %<pat>,%<repl>,$(VAR))``, not a whole-word match. The
    ``%`` is implicit, and leaving it out silently returns every word
    unchanged, which then looks like the Makefile listed no objects at all.
    """
    if "%" in pat:
        return " ".join(_patsubst(pat, repl, w) for w in var_value.split())
    return " ".join(_patsubst("%" + pat, "%" + repl, w)
                    for w in var_value.split())


def _find_close(text: str, start: int) -> int:
    """Index of the ``)``/``}`` that closes the group opened before *start*.

    A make function's arguments may contain nested ``$(...)``, so the closing
    paren cannot be found by searching for the first one. Counting depth is the
    only way to read ``$(foreach d,a b,$(d)/x)`` correctly.
    """
    depth = 1
    i = start
    while i < len(text):
        ch = text[i]
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _expand_functions(text: str, plan: BuildPlan, depth: int) -> str:
    """Replace every ``$(func ...)`` call, innermost first.

    Working left to right and re-scanning after each replacement is what makes
    nesting work: the inner call is expanded before the outer one sees it.
    """
    out: list[str] = []
    i = 0
    while i < len(text):
        m = _FUNC_HEAD.match(text, i)
        if not m:
            out.append(text[i])
            i += 1
            continue
        close = _find_close(text, m.end())
        if close < 0:
            # Unbalanced: leave the text alone rather than eating the rest.
            out.append(text[i])
            i += 1
            continue
        args = _split_args(text[m.end():close])
        out.append(_apply_function(m.group(1), args, plan, depth))
        i = close + 1
    return "".join(out)


def expand_vars(text: str, plan: BuildPlan, depth: int = 0,
                target: str | None = None) -> str:
    """Expand ``$(...)`` references in *text* using *plan*'s variables.

    *target* is the rule target, for ``$@``. A recipe is expanded once per
    target, because that is how make runs it: ``$(SUBDIRS): ; $(MAKE) -C $@``
    is one sub-make per directory, not one sub-make called ``$@``.
    """
    if depth > 32 or "$" not in text:
        return text

    # Substitution references first: $(SRC:%.c=%.o) is not a variable lookup.
    def subst(m: re.Match) -> str:
        var, pat, repl = m.group(1), m.group(2), m.group(3)
        return _subst_ref(plan.variables.get(var, ""), pat, repl)

    text = _SUBST_REF.sub(subst, text)
    text = _expand_functions(text, plan, depth)

    def var(m: re.Match) -> str:
        # A value stored by "=" is recursive and may itself contain $(...), so
        # it is expanded on use. The depth guard stops a self-referential
        # variable from recursing forever.
        return expand_vars(plan.variables.get(m.group(1), ""), plan, depth + 1)

    text = _VAR_REF.sub(var, text)

    def short(m: re.Match) -> str:
        # $@ is the target. The rest ($<, $^, $*, $?, $%) are prerequisites or
        # stems, which name no directory a sub-make could be run in, so they
        # expand to nothing.
        return target or "" if m.group(1) == "@" else ""

    text = _SHORT_VAR.sub(short, text)
    return text


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _logical_lines(text: str) -> list[tuple[str, bool]]:
    """Join backslash continuations and drop comments.

    Returns ``(line, is_recipe)`` pairs. A comment is stripped only when the
    ``#`` is not escaped, which is what make does.

    Recipe lines are kept, not discarded. The link line is a recipe, and it is
    where ``-lfoo`` and ``libbar.a`` usually appear -- a Makefile whose
    prerequisites are only ``$(OBJ)`` still links half its libraries from the
    command. They are marked so the caller can treat them differently: a recipe
    is scanned for link flags, never for declarations.
    """
    out: list[tuple[str, bool]] = []
    buf = ""
    recipe = False
    joining = False
    for raw in text.splitlines():
        if raw.startswith("\t"):
            # A recipe line. It may still be a continuation; keep it whole.
            line = raw[1:]
            if line.endswith("\\"):
                buf += line[:-1].rstrip() + " "
                recipe = True
                joining = True
                continue
            out.append((buf + (line.lstrip() if joining else line), True))
            buf = ""
            recipe = False
            joining = False
            continue
        line = raw
        # strip an unescaped comment
        idx = 0
        while True:
            idx = line.find("#", idx)
            if idx < 0:
                break
            if idx > 0 and line[idx - 1] == "\\":
                idx += 1
                continue
            line = line[:idx]
            break
        if line.endswith("\\"):
            # A continuation joins with a single space, and the next line's
            # leading whitespace is not part of the value. Keeping it would
            # turn "one \\\n    two" into "one      two".
            buf += line[:-1].rstrip() + " "
            joining = True
            continue
        buf += line.lstrip() if joining else line
        if buf.strip():
            out.append((buf, recipe))
        buf = ""
        recipe = False
        joining = False
    if buf.strip():
        out.append((buf, recipe))
    return out


def _resolve_include(spec: str, plan: BuildPlan) -> list[pathlib.Path]:
    """Turn an include argument into existing files, expanding globs."""
    found: list[pathlib.Path] = []
    for word in spec.split():
        if "$" in word:
            plan.unresolved.append(f"include {word}")
            continue
        p = pathlib.Path(word)
        if not p.is_absolute():
            p = plan.root / p
        if any(ch in str(p) for ch in "*?["):
            found.extend(sorted(x for x in p.parent.glob(p.name) if x.is_file()))
        elif p.is_file():
            found.append(p)
        else:
            # A missing -include is normal; a missing include is a problem,
            # but either way it is not fatal to the graph.
            plan.notes.append(f"include not found: {word}")
    return found


def _follow_lib_makefile(word: str, plan: BuildPlan, depth: int,
                         seen: set) -> None:
    """Read the Makefile that builds a library prerequisite.

    ``prog: libmath/libmath.a`` names the archive, and ``libmath/Makefile``
    names the sources inside it. Without following that second file the archive
    is a single opaque prerequisite and every routine in it is invisible.
    """
    lib = pathlib.Path(word)
    if not lib.is_absolute():
        lib = plan.root / lib
    directory = lib.parent
    if not directory.is_dir():
        return
    target = find_makefile(directory)
    if target is None or target in seen:
        return
    try:
        sub = read_makefile(target, _depth=depth + 1, _seen=seen)
    except MakeError as exc:
        plan.notes.append(f"library makefile {target}: {exc}")
        return
    # Recorded, not merged: the library's sources and -L paths are relative to
    # the library's own directory. The caller scans it as its own repo.
    if target not in plan.submakefiles:
        plan.submakefiles.append(target)
    plan.unresolved.extend(sub.unresolved)
    plan.notes.extend(sub.notes)


def _follow_submake(recipe: str, plan: BuildPlan, depth: int,
                    seen: set) -> None:
    """Read the Makefile a recursive ``$(MAKE) -C dir`` recipe would build.

    A project with a library almost always builds it with a sub-make:

        libmath.a:
        \t$(MAKE) -C libmath

    The library's sources are listed only in ``libmath/Makefile``. Without
    following the sub-make, the library is a name with no routines behind it,
    and a bug inside it is unreachable -- which is exactly the case this
    feature exists to cover.

    The sub-make is *read*, never run. ``-C dir`` and ``--directory=dir`` give
    the directory; ``-f file`` gives the makefile name.
    """
    if "make" not in recipe.lower():
        return
    words = recipe.split()
    directory = None
    makefile = None
    for i, word in enumerate(words):
        if word in ("-C", "--directory") and i + 1 < len(words):
            directory = words[i + 1]
        elif word.startswith("--directory="):
            directory = word.split("=", 1)[1]
        elif word.startswith("-C") and len(word) > 2:
            directory = word[2:]
        elif word in ("-f", "--file", "--makefile") and i + 1 < len(words):
            makefile = words[i + 1]
        elif word.startswith("--file=") or word.startswith("--makefile="):
            makefile = word.split("=", 1)[1]
    if directory is None:
        return

    sub_dir = pathlib.Path(directory)
    if not sub_dir.is_absolute():
        sub_dir = plan.root / sub_dir
    if not sub_dir.is_dir():
        plan.notes.append(f"sub-make directory not found: {directory}")
        return

    target = sub_dir / makefile if makefile else find_makefile(sub_dir)
    if target is None or not target.is_file():
        plan.notes.append(f"sub-make has no makefile: {sub_dir}")
        return
    if target in seen:
        return

    try:
        sub = read_makefile(target, _depth=depth + 1, _seen=seen)
    except MakeError as exc:
        plan.notes.append(f"sub-make {target}: {exc}")
        return

    # The sub-make is recorded, not merged. Its sources are relative to its
    # own directory, and its -L paths are relative to that directory too, so
    # folding them into this plan would resolve them against the wrong root.
    # The caller scans each sub-makefile as its own repo, which is also what
    # makes the report able to say which library a routine came from.
    if target not in plan.submakefiles:
        plan.submakefiles.append(target)
    plan.unresolved.extend(sub.unresolved)
    plan.notes.extend(sub.notes)


def _classify_prereq(word: str, plan: BuildPlan) -> None:
    """Record one prerequisite as a source, a library, or nothing."""
    if not word or word.startswith("-"):
        return
    if word.startswith("-l"):
        plan.add_lib_name(word[2:])
        return
    if word.startswith("-L"):
        return
    p = pathlib.Path(word)
    if not p.is_absolute():
        p = plan.root / p
    suffix = p.suffix
    if suffix in LIB_SUFFIXES:
        if p.is_file():
            plan.add_lib(p)
        else:
            plan.add_lib_name(p.stem[3:] if p.stem.startswith("lib") else p.stem)
        return
    if suffix in SOURCE_SUFFIXES:
        if p.is_file():
            plan.add_source(p)
        else:
            # The same word is classified twice: once as a rule prerequisite
            # and once from the variable harvest. One note per missing name,
            # or the report repeats itself and buries the other findings.
            note = f"source not found: {word}"
            if note not in plan.notes:
                plan.notes.append(note)
        return
    # An object file: its source is the same stem. Record the source if it
    # exists, because that is the file a reader wants to open.
    if suffix == ".o":
        for src_suffix in SOURCE_SUFFIXES:
            cand = p.with_suffix(src_suffix)
            if cand.is_file():
                plan.add_source(cand)
                return


def read_makefile(path: pathlib.Path | str, *, _depth: int = 0,
                  _seen: set | None = None) -> BuildPlan:
    """Read *path* and everything it includes, returning a :class:`BuildPlan`."""
    p = pathlib.Path(path)
    if not p.is_absolute():
        p = p.resolve()
    if not p.is_file():
        raise MakeError(f"no such makefile: {p}")

    seen = _seen if _seen is not None else set()
    plan = BuildPlan(p)
    if _depth > MAX_INCLUDE_DEPTH:
        plan.notes.append("include nesting too deep; stopped")
        return plan
    if p in seen:
        plan.notes.append(f"include cycle at {p.name}; stopped")
        return plan
    seen.add(p)

    try:
        text = p.read_text(errors="replace")
    except OSError as exc:
        raise MakeError(f"cannot read {p}: {exc}") from exc

    #: Targets of the rule whose recipe is being read. A recipe runs once per
    #: target, so `$@` is only meaningful against this list.
    rule_targets: list[str] = []

    for line, is_recipe in _logical_lines(text):
        stripped = line.strip()

        if is_recipe:
            # `$(SUBDIRS): ; $(MAKE) -C $@` is the canonical recursive-make
            # idiom, and expanding `$@` to nothing meant the sub-makes were
            # never followed: the libraries were invisible and every call into
            # them was unresolved.
            for target in rule_targets or [None]:
                expanded = expand_vars(stripped, plan, target=target)
                for word in expanded.split():
                    if word.startswith("-l") and len(word) > 2:
                        plan.add_lib_name(word[2:])
                    elif word.startswith("-L") and len(word) > 2:
                        # A relative -L is relative to the Makefile that wrote
                        # it, not to the top of the tree. Recording it verbatim
                        # meant `-L../liba` in main/Makefile resolved against
                        # the root and pointed at a directory that does not
                        # exist.
                        plan.add_lib_dir(word[2:])
                    elif word.startswith("-I") and len(word) > 2:
                        # -I is where the .inc and .h files live. The scanner
                        # needs it to resolve an INCLUDE that is not beside the
                        # file doing the including.
                        plan.add_include_dir(word[2:])
                    elif word.endswith(LIB_SUFFIXES):
                        _classify_prereq(word, plan)
                # A recursive make is how a project builds its libraries. The
                # sub-make's own Makefile is the only place its sources are
                # listed, so it has to be read or the library is invisible.
                _follow_submake(expanded, plan, _depth, seen)
            continue

        m = _INCLUDE.match(stripped)
        if m:
            raw_spec = m.group(1)
            # A variable that expands to nothing leaves an include that cannot
            # be resolved. Recording the raw text is what lets the report say
            # "this file's includes are computed" instead of silently scanning
            # a tree that is missing half its sources.
            if "$" in raw_spec:
                # The include name is computed. Record it whether or not the
                # expansion produced something: a partially expanded name is
                # just as unreliable as an empty one.
                plan.unresolved.append(f"include {raw_spec.strip()}")
            for inc in _resolve_include(expand_vars(raw_spec, plan), plan):
                plan.includes.append(inc)
                sub = read_makefile(inc, _depth=_depth + 1, _seen=seen)
                # Included files contribute variables and rules to the same
                # namespace, which is what make does.
                plan.variables.update(sub.variables)
                plan.targets.update(sub.targets)
                for s in sub.sources:
                    plan.add_source(s)
                for lib in sub.libs:
                    plan.add_lib(lib)
                for name in sub.lib_names:
                    plan.add_lib_name(name)
                for d in sub.lib_dirs:
                    plan.add_lib_dir(d)
                for d in sub.include_dirs:
                    plan.add_include_dir(d)
                # A sub-make reached from an included file is still a
                # sub-make. Dropping it here meant a project whose top-level
                # Makefile only does `include build.mk` lost every library
                # build.mk recursed into.
                for sm in sub.submakefiles:
                    if sm not in plan.submakefiles:
                        plan.submakefiles.append(sm)
                plan.unresolved.extend(sub.unresolved)
                plan.notes.extend(sub.notes)
            continue

        m = _ASSIGN.match(stripped)
        if m:
            name, op, value = m.group(1), m.group(2), m.group(3)
            if op == "?=":
                if name not in plan.variables:
                    plan.variables[name] = expand_vars(value, plan)
            elif op == "+=":
                old = plan.variables.get(name, "")
                plan.variables[name] = (old + " " + expand_vars(value, plan)).strip()
            elif op == "!=":
                # Shell assignment: never executed.
                plan.unresolved.append(f"{name} != {value}")
                plan.variables[name] = ""
            else:  # = and := and ::=
                # "=" is recursive: the value is expanded when it is used, not
                # when it is assigned. Expanding it here would destroy a
                # $(call ...) body, whose $(1)/$(2) only mean something once
                # the call binds them. ":=" is immediate and expands now.
                if op == "=":
                    plan.variables[name] = value
                else:
                    plan.variables[name] = expand_vars(value, plan)
            continue

        m = _RULE.match(stripped)
        if m:
            targets = expand_vars(m.group(1), plan).split()
            prereqs = expand_vars(m.group(2), plan).split()
            rule_targets = targets
            for t in targets:
                plan.targets.setdefault(t, []).extend(prereqs)
            for word in prereqs:
                _classify_prereq(word, plan)
                # A library built as a prerequisite has its own Makefile, and
                # that is the only place its sources are listed. Following it
                # is what makes a bug inside the library reachable.
                if word.endswith(LIB_SUFFIXES):
                    _follow_lib_makefile(word, plan, _depth, seen)
            continue

    # A variable whose value is a list of source files is a source list, even
    # when no rule in this file consumes it. A library Makefile often only
    # declares ``SRC = $(wildcard *.f)`` and leaves the rule to a pattern rule
    # or an included file; without this the library looks empty.
    #
    # The same pass picks up ``-L`` and ``-l`` from a variable. ``LIBS = -Llib
    # -lmath`` is the conventional place for them, and a Makefile whose recipe
    # is in an included file would otherwise lose every library it links.
    for value in plan.expanded_variables().values():
        for word in value.split():
            if word.endswith(SOURCE_SUFFIXES):
                _classify_prereq(word, plan)
            elif word.startswith("-l") and len(word) > 2:
                plan.add_lib_name(word[2:])
            elif word.startswith("-L") and len(word) > 2:
                plan.add_lib_dir(word[2:])
            elif word.startswith("-I") and len(word) > 2:
                plan.add_include_dir(word[2:])

    return plan


def find_makefile(directory: pathlib.Path | str) -> pathlib.Path | None:
    """Locate the makefile in *directory*, preferring GNUmakefile."""
    d = pathlib.Path(directory)
    for name in ("GNUmakefile", "makefile", "Makefile"):
        p = d / name
        if p.is_file():
            return p
    return None
