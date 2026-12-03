"""Packaging guards: the declared Python range must match what actually runs.

The range is a promise to whoever runs the tool on the target machine, and a
promise that drifts silently is worse than none. The range is conservative on
purpose: >=3.8,<3.12. 3.12 is excluded even though the suite passes on it,
because this runs unattended on a locked-down RHEL 8 box and a major interpreter
change is not something to accept without a reason.
"""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
PYVER = ROOT / ".python-version"

AGREED_RANGE = ">=3.8,<3.12"


def requires_python() -> str:
    m = re.search(r'^requires-python\s*=\s*"([^"]+)"',
                  PYPROJECT.read_text(), re.M)
    assert m is not None, "requires-python missing from pyproject.toml"
    return m.group(1)


def parse_bounds(spec: str):
    """Return (lower, upper) as (major, minor) from a PEP 440 specifier."""
    lower = upper = None
    for part in spec.split(","):
        m = re.match(r"(>=|>|<=|<)\s*(\d+)\.(\d+)", part.strip())
        if m:
            bounds = (int(m.group(2)), int(m.group(3)))
            if m.group(1) in (">=", ">"):
                lower = bounds
            else:
                upper = bounds
    return lower, upper


def test_requires_python_is_the_agreed_range():
    assert requires_python() == AGREED_RANGE, (
        "requires-python changed; update this test and re-run the suite on the "
        "affected versions")


def test_current_interpreter_is_supported():
    """The suite must never run on a version the package excludes."""
    lo, hi = parse_bounds(requires_python())
    here = (sys.version_info.major, sys.version_info.minor)
    if lo:
        assert here >= lo, f"running on {here}, below declared {lo}"
    if hi:
        assert here < hi, f"running on {here}, at or above declared {hi}"


def test_pinned_interpreter_inside_declared_range():
    """uv provisions .python-version, so it must satisfy requires-python."""
    pin = PYVER.read_text().strip()
    assert re.fullmatch(r"\d+\.\d+", pin), f"expected 'X.Y', got {pin!r}"
    here = tuple(int(p) for p in pin.split("."))
    lo, hi = parse_bounds(requires_python())
    if lo:
        assert here >= lo, f"pinned {pin} is below requires-python {lo}"
    if hi:
        assert here < hi, f"pinned {pin} is at or above requires-python {hi}"


def test_lock_exists_and_agrees_on_the_range():
    """A committed uv.lock is what makes the target install reproducible."""
    lock = ROOT / "uv.lock"
    assert lock.is_file(), "uv.lock missing; run `uv lock`"
    m = re.search(r'^requires-python\s*=\s*"([^"]+)"', lock.read_text(), re.M)
    assert m is not None, "uv.lock has no requires-python"
    # uv normalises ",<3.12" to ", <3.12"; compare the numbers, not the string.
    observed = m.group(1)
    lo, hi = parse_bounds(requires_python())
    assert f"{lo[0]}.{lo[1]}" in observed, f"lock {observed!r} vs >={lo}"
    assert f"{hi[0]}.{hi[1]}" in observed, f"lock {observed!r} vs <{hi}"


def test_declared_runtime_dependencies_are_empty():
    """The tool must install with no network access on the target machine."""
    m = re.search(r"^dependencies\s*=\s*\[(.*?)\]",
                  PYPROJECT.read_text(), re.M | re.S)
    assert m is not None, "dependencies field missing"
    assert m.group(1).strip() == "", (
        "runtime dependencies were added; the target machine may have no PyPI "
        "access")


def test_pytest_stays_in_a_dev_group():
    """`uv run f77port` must not install the test tools.

    tomllib would need 3.11, and this package supports 3.8, so the parse is
    textual -- the shape being checked is a single section header.
    """
    text = PYPROJECT.read_text()
    assert re.search(r"^\[dependency-groups\]", text, re.M), \
        "pytest should live in a [dependency-groups] dev group"
    assert re.search(r'^dev\s*=\s*\[[^\]]*pytest', text, re.M | re.S)