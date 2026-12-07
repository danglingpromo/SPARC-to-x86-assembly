"""Find the routines a source file defines and the ones it calls.

Two languages, one shape. A :class:`Routine` is a named thing with a file and a
line, a list of callee names, and a flag saying whether it is defined here or
only referenced. That is all the call graph needs, and keeping both languages in
one model is what lets a Fortran routine call a C function and have the edge
appear.

The scanners are lexical, not compilers. They read fixed-form Fortran (columns
1-5 labels, column 6 continuation, column 7+ statement) and free-form Fortran
(``&`` continuation), and C. They do not preprocess, so a call hidden behind a
macro is invisible -- that is recorded as a limitation rather than guessed at.

What is deliberately *not* a call:

* a Fortran ``INTRINSIC`` such as ``SQRT`` or ``ABS`` -- it has no source file,
  and an edge to it would send the reader nowhere;
* a C keyword or a standard library function (``printf``, ``malloc``) -- same
  reason, and the list is short and explicit rather than clever;
* a name in a comment or a string literal.

A call that cannot be resolved to a definition is kept, marked ``external``.
That is the interesting case: it is either a library routine or a routine in a
tree the Makefile did not mention, and both are worth showing.
"""

from __future__ import annotations

import pathlib
import re

from . import includes

#: Fortran intrinsics. A CALL to one of these is not an edge.
FORTRAN_INTRINSICS = frozenset("""
abs achar acos acosd acosh aimag aint all allocated anint any asin asind asinh
associated atan atan2 atan2d atand atanh bit_size btest ceiling char cmplx conjg
cos cosd cosh count cshift date_and_time dble digits dim dot_product dprod dshiftl
dshiftr eoshift epsilon erf erfc erfc_scaled exp exponent extends_type_of floor
fraction gamma huge hypot iachar iand ibclr ibits ibset ichar ieor image_index
index int ior iparity ishft ishftc is_iostat_end is_iostat_eor kind lbound
lcobound leadz len len_trim lge lgt lle llt log log10 log_gamma logical maskl
maskr matmul max maxexponent maxloc maxval merge merge_bits min minexponent
minloc minval mod modulo move_alloc mvbits nearest new_line nint norm2 not null
num_images pack parity popcnt poppar precision present product radix random_number
random_seed range rank real repeat reshape rrspacing scale scan selected_char_kind
selected_int_kind selected_real_kind set_exponent shape shifta shiftl shiftr
sign sin sind sinh size spacing spread sqrt storage_size sum system_clock tan
tand tanh this_image tiny trailz transfer transpose trim ubound ucobound unpack
verify
""".split())

#: C library functions that are never worth an edge. Short on purpose: a long
#: list would start hiding real project functions that happen to share a name.
C_LIBRARY = frozenset("""
printf fprintf sprintf snprintf vprintf vfprintf vsprintf vsnprintf puts fputs
putchar fputc getchar fgetc fgets fread fwrite fopen fclose fflush fseek ftell
rewind feof ferror perror scanf fscanf sscanf malloc calloc realloc free memcpy
memmove memset memcmp strlen strcpy strncpy strcat strncat strcmp strncmp strchr
strrchr strstr strtok strdup strerror atoi atol atof strtol strtod strtoul
exit abort assert qsort bsearch time clock getenv system pow sqrt exp log log10
sin cos tan asin acos atan atan2 sinh cosh tanh fabs floor ceil fmod round trunc
fmin fmax isnan isinf signbit
""".split())

#: C keywords that look like calls in a naive scan.
C_KEYWORDS = frozenset("""
if else while for do switch case return sizeof typeof alignof _Alignof
_Generic static_assert defined
""".split())

#: Suffixes this scanner understands.
FORTRAN_SUFFIXES = (".f", ".F", ".for", ".f77", ".f90", ".f95", ".f03", ".f08")
C_SUFFIXES = (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh")

#: A Fortran routine header. Fixed and free form both land here after the
#: statement text is extracted. The type prefix is optional and may be several
#: words: ``REAL FUNCTION F``, ``DOUBLE PRECISION FUNCTION G``,
#: ``INTEGER*4 FUNCTION H``, ``COMPLEX*16 FUNCTION C``.
_F_SUB = re.compile(
    r"^\s*(?:(?:recursive|pure|elemental|impure|module)\s+)*"
    r"(?:(?:integer|real|double\s+precision|doubleprecision|complex|logical|"
    r"character|byte)\s*(?:\*\s*\d+)?\s+)?"
    r"(subroutine|function)\s+([A-Za-z_]\w*)", re.I)

#: ``END`` of a program unit, which closes the current routine.
_F_END = re.compile(r"^\s*end\s*(?:subroutine|function|program)?\s*$", re.I)

#: ``PROGRAM name`` -- a main program is a routine too, and it is the root.
_F_PROGRAM = re.compile(r"^\s*program\s+([A-Za-z_]\w*)", re.I)

#: ``CALL name`` and ``CALL name(args)``.
_F_CALL = re.compile(r"\bcall\s+([A-Za-z_]\w*)", re.I)

#: A function used in an expression: ``x = foo(a,b)``. The lookbehind rejects
#: ``a(i)`` (array reference) and ``x**2``; the keyword filter rejects ``IF``.
_F_FUNC_USE = re.compile(r"(?<![\w.%])([A-Za-z_]\w*)\s*\(", re.I)

#: ``EXTERNAL foo, bar`` -- declares a callee without calling it.
_F_EXTERNAL = re.compile(r"^\s*external\s+(.+)$", re.I)

#: A C function definition: a type, a name, a parameter list, and then either
#: a body on the same line or nothing (the brace is on the next line).
#:
#: The parameter list is matched as a balanced-ish group rather than "anything
#: up to the end of the line", because a one-line definition has a body after
#: it: ``int f(int v) { return v; }``. Requiring the line to end at the ``(``
#: made every one-line function invisible, which is common in small helpers and
#: in headers.
_C_DEF = re.compile(
    r"^[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(\{.*)?$")

#: A C call: an identifier followed by ``(``.
_C_CALL = re.compile(r"(?<![\w.>])([A-Za-z_]\w*)\s*\(")


class Routine:
    """One named routine: where it is, what it calls, whether it is defined."""

    __slots__ = ("name", "lang", "file", "line", "calls", "defined",
                 "external_decls", "signature")

    def __init__(self, name: str, lang: str, file: pathlib.Path, line: int,
                 defined: bool = True) -> None:
        self.name = name
        self.lang = lang
        self.file = file
        self.line = line
        self.calls: list[str] = []
        self.defined = defined
        self.external_decls: list[str] = []
        self.signature = ""

    def add_call(self, name: str) -> None:
        if name and name not in self.calls:
            self.calls.append(name)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Routine {self.name} {self.lang} {self.file.name}:{self.line}>"


class ScanResult:
    """Everything one file contributed."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        self.routines: list[Routine] = []
        self.notes: list[str] = []

    def add(self, r: Routine) -> None:
        self.routines.append(r)


# ---------------------------------------------------------------------------
# Fortran
# ---------------------------------------------------------------------------


def _fortran_statements(text: str, free_form: bool) -> list[tuple[int, str]]:
    """Yield ``(line_number, statement)`` with continuations joined.

    Fixed form: column 1 is a comment marker (``C``/``c``/``*``/``!``), columns
    1-5 are a label, column 6 is a continuation marker, and the statement starts
    at column 7. Free form: ``&`` at the end continues, ``&`` at the start of
    the next line resumes mid-token.

    Getting this wrong is not cosmetic: a fixed-form file read as free-form
    loses every statement that starts in column 7 after a label, and a
    continuation read as a new statement invents calls that are not there.
    """
    out: list[tuple[int, str]] = []
    buf = ""
    start = 0

    for lineno, raw in enumerate(text.splitlines(), 1):
        if free_form:
            line = raw
            # A trailing comment is not part of the statement.
            bang = _find_comment(line)
            if bang >= 0:
                line = line[:bang]
            if not line.strip():
                continue
            if line.rstrip().endswith("&"):
                if not buf:
                    start = lineno
                buf += line.rstrip()[:-1] + " "
                continue
            if line.lstrip().startswith("&"):
                buf += line.lstrip()[1:]
                continue
            if buf:
                out.append((start, buf + line))
                buf = ""
            else:
                out.append((lineno, line))
            continue

        # Fixed form.
        if not raw.strip():
            continue
        first = raw[0]
        if first in "Cc*!":
            continue
        if first == "d" or first == "D":
            # Debug lines are comments unless -DD is in effect. Treating them
            # as code would invent calls from commented-out statements.
            continue
        cont = len(raw) > 5 and raw[5] not in " 0"
        body = raw[6:] if len(raw) > 6 else ""
        bang = _find_comment(body)
        if bang >= 0:
            body = body[:bang]
        if cont and buf:
            buf += " " + body.strip()
            continue
        if buf:
            out.append((start, buf))
        buf = body.strip()
        start = lineno
    if buf:
        out.append((start, buf))
    return out


def _find_comment(line: str) -> int:
    """Index of a ``!`` comment start, ignoring ``!`` inside a string."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "!":
            return i
    return -1


def _strip_strings(line: str) -> str:
    """Blank out string literals so a name inside one is not a call."""
    out = []
    quote = ""
    for ch in line:
        if quote:
            if ch == quote:
                quote = ""
            out.append(" ")
            continue
        if ch in "'\"":
            quote = ch
            out.append(" ")
            continue
        out.append(ch)
    return "".join(out)


def scan_fortran(path: pathlib.Path, text: str | None = None,
                 resolver=None) -> ScanResult:
    """Find the routines in one Fortran file and what each one calls.

    *resolver* is an :class:`f77port.includes.Resolver`. When given, every
    ``INCLUDE 'file'`` is replaced by that file's contents before scanning, so
    a ``CALL`` written in a shared ``.inc`` is attributed to the routine that
    includes it. Without it a routine whose calls all live in an include looks
    like a leaf, which is the "unresolved calls" symptom this exists to fix.
    """
    res = ScanResult(path)
    if text is None:
        try:
            text = path.read_text(errors="replace")
        except OSError as exc:
            # An unreadable file is a fact about the tree, not a crash. The
            # caller reports it; the scan returns nothing.
            res.notes.append(f"cannot read {path}: {exc}")
            return res

    if resolver is not None:
        text = resolver.expand(text, path)

    # Free form is signalled by the suffix, and by a ``!`` comment in column 1
    # of a file that otherwise has no fixed-form markers. The suffix is the
    # reliable signal; the heuristic only breaks ties.
    free_form = path.suffix.lower() in (".f90", ".f95", ".f03", ".f08")

    current: Routine | None = None
    for lineno, stmt in _fortran_statements(text, free_form):
        code = _strip_strings(stmt)

        m = _F_PROGRAM.match(code)
        if m:
            current = Routine(m.group(1), "fortran", path, lineno)
            res.add(current)
            continue

        m = _F_SUB.match(code)
        if m:
            current = Routine(m.group(2), "fortran", path, lineno)
            current.signature = stmt.strip()
            res.add(current)
            continue

        if _F_END.match(code):
            current = None
            continue

        if current is None:
            continue

        for m in _F_CALL.finditer(code):
            name = m.group(1)
            if name.lower() not in FORTRAN_INTRINSICS:
                current.add_call(name)

        m = _F_EXTERNAL.match(code)
        if m:
            for name in re.split(r"[,\s]+", m.group(1).strip()):
                if name and name.lower() not in FORTRAN_INTRINSICS:
                    current.external_decls.append(name)

        # A function used in an expression. Only names that are not already
        # known to be arrays or variables can be told apart lexically, so this
        # is filtered hard: intrinsics out, and a name that was declared as an
        # array in this file is not a call.
        for m in _F_FUNC_USE.finditer(code):
            name = m.group(1)
            low = name.lower()
            if low in FORTRAN_INTRINSICS or low in _F_STATEMENT_WORDS:
                continue
            if low == current.name.lower():
                continue
            # ``x = a(i)`` where a is an array is indistinguishable from a
            # function call without a symbol table. Requiring the name to be
            # declared EXTERNAL, or to appear as ``CALL``, keeps the graph
            # honest; the expression form is recorded only when the file
            # declares it EXTERNAL.
            if name in current.external_decls:
                current.add_call(name)

    return res


#: Words that appear before ``(`` in Fortran but are not function calls.
_F_STATEMENT_WORDS = frozenset("""
if elseif while where elsewhere forall do enddo then and or not eq ne lt le gt
ge write read print open close inquire format call goto go to continue return
stop pause allocate deallocate nullify dimension common save data parameter
implicit integer real double complex logical character type structure record
union map pointer target allocatable intent optional external intrinsic
""".split())


# ---------------------------------------------------------------------------
# C
# ---------------------------------------------------------------------------


def _c_code_lines(text: str) -> list[tuple[int, str]]:
    """Strip comments and string literals, keeping line numbers.

    A call inside a comment or a string is not a call, and a ``/* ... */`` that
    spans lines must not swallow the code after it.
    """
    out: list[tuple[int, str]] = []
    in_block = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = []
        i = 0
        quote = ""
        while i < len(raw):
            ch = raw[i]
            if in_block:
                if ch == "*" and i + 1 < len(raw) and raw[i + 1] == "/":
                    in_block = False
                    i += 2
                    continue
                i += 1
                continue
            if quote:
                if ch == "\\":
                    i += 2
                    continue
                if ch == quote:
                    quote = ""
                i += 1
                continue
            if ch == "/" and i + 1 < len(raw) and raw[i + 1] == "*":
                in_block = True
                i += 2
                continue
            if ch == "/" and i + 1 < len(raw) and raw[i + 1] == "/":
                break
            if ch in "'\"":
                quote = ch
                line.append(" ")
                i += 1
                continue
            line.append(ch)
            i += 1
        out.append((lineno, "".join(line)))
    return out


#: ``#define NAME(args) body`` -- a function-like macro. A macro that expands
#: to a call is a call the program makes, and a project that wraps its
#: arithmetic in macros otherwise looks like it calls nothing.
_C_MACRO = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*(.*)$")


def _c_macro_calls(text: str) -> dict[str, list[str]]:
    """Map each function-like macro to the calls its body makes.

    Only the body is scanned, and only names that are not keywords or library
    functions are kept. The point is to let a caller of ``CHECK(x)`` inherit
    the calls ``CHECK`` expands to, so the graph shows the real dependency
    rather than stopping at a macro name that resolves to nothing.
    """
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        m = _C_MACRO.match(line)
        if not m:
            continue
        name, _params, body = m.group(1), m.group(2), m.group(3)
        calls: list[str] = []
        for cm in _C_CALL.finditer(body):
            target = cm.group(1)
            if target in C_KEYWORDS or target in C_LIBRARY:
                continue
            if target == name:
                continue
            if target not in calls:
                calls.append(target)
        if calls:
            out[name] = calls
    return out


def scan_c(path: pathlib.Path, text: str | None = None,
           resolver=None) -> ScanResult:
    """Find the functions in one C file and what each one calls.

    *resolver* is an :class:`f77port.includes.Resolver`. When given, quoted
    ``#include "local.h"`` lines are replaced by the header's contents, so an
    ``inline`` function or a macro defined in a shared header is visible. An
    angle-bracket include is never followed: reading ``/usr/include`` would add
    thousands of routines that are not part of the program.
    """
    res = ScanResult(path)
    if text is None:
        try:
            text = path.read_text(errors="replace")
        except OSError as exc:
            res.notes.append(f"cannot read {path}: {exc}")
            return res

    if resolver is not None:
        text = resolver.expand(text, path)

    # A macro that expands to a call is a call. Collected first so a caller of
    # the macro can inherit its targets.
    macros = _c_macro_calls(text)

    lines = _c_code_lines(text)
    current: Routine | None = None
    depth = 0
    pending: tuple[str, int] | None = None

    for lineno, line in lines:
        # A definition is a name followed by a parameter list, with no
        # semicolon before the brace. A prototype ends in ``;`` and is skipped.
        # The brace may be on the same line, so a one-line function is a
        # definition too.
        if current is None:
            m = _C_DEF.match(line)
            if m and not line.rstrip().endswith(";"):
                name = m.group(1)
                if name not in C_KEYWORDS:
                    pending = (name, lineno)

        # Open a pending definition as soon as its brace appears, whether that
        # is this line or a later one.
        if current is None and pending is not None and "{" in line:
            name, start = pending
            current = Routine(name, "c", path, start)
            current.signature = line.strip()
            res.add(current)
            pending = None
            depth = 0

        if current is not None:
            for m in _C_CALL.finditer(line):
                name = m.group(1)
                if name in C_KEYWORDS or name in C_LIBRARY:
                    continue
                if name == current.name:
                    continue
                current.add_call(name)
                # A macro call stands for the calls its body makes. Recording
                # both keeps the macro visible and makes the real dependency
                # reachable, instead of stopping at a name that resolves to
                # nothing.
                for target in macros.get(name, ()):
                    current.add_call(target)
            depth += line.count("{") - line.count("}")
            if depth <= 0 and "}" in line:
                current = None
                depth = 0

    return res


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


def language_of(path: pathlib.Path) -> str | None:
    """``"fortran"``, ``"c"``, or None if this file is not source we scan.

    An include file is None. A ``.inc`` or ``.h`` is not a translation unit:
    scanning it standalone would invent a routine for every declaration block
    and credit it with calls it does not make. Its contents are read through
    the file that includes it, which is where the calls actually belong.
    """
    suffix = path.suffix
    if suffix in includes.INCLUDE_SUFFIXES:
        return None
    if suffix in FORTRAN_SUFFIXES:
        return "fortran"
    if suffix in C_SUFFIXES:
        return "c"
    return None


def scan_file(path: pathlib.Path, resolver=None) -> ScanResult:
    """Scan one file, choosing the scanner by suffix.

    *resolver* is passed through so an ``INCLUDE`` or a quoted ``#include`` is
    inlined before scanning.
    """
    lang = language_of(path)
    if lang == "fortran":
        return scan_fortran(path, resolver=resolver)
    if lang == "c":
        return scan_c(path, resolver=resolver)
    return ScanResult(path)
