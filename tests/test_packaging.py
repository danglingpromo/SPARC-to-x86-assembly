"""Packaging guards: the declared python range must match what actually runs.

This exists because the range is a promise to the person running the tool on the
target machine, and a promise that drifts silently is worse than no promise. Two
failure modes it catches:

* ``requires-python`` is widened or narrowed without anyone testing that the
  suite still passes on a version inside the new bound.
* ``.python-version`` (what uv provisions) drifts outside
  ``requires-python`` (what the package declares), which makes ``uv sync`` fail
  on a machine that has only the pinned interpreter.

The version range is conservative on purpose: >=3.8,<3.12. 3.12 is excluded
despite the suite passing on it, because this is a build-tooling package that
has to run unattended on a locked-down RHEL 8 machine, and a major interpreter
change is not something to accept without a reason to.
"""

from __future__ import annotations

import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
PYVER = ROOT / ".python-version"


def _requires_python() -> str:
    text = PYPROJECT.read_text()
    m = re.search(r'^requires-python\s*=\s*"([^"]+)"', text, re.M)
    if m is None:
        raise AssertionError("requires-python missing from pyproject.toml")
    return m.group(1)


def _pinned() -> str:
    return PYVER.read_text().strip()


def _parse_boundaries(spec: str) -> tuple[tuple[int, int] | None,
                                          tuple[int, int] | None]:
    """Return (lower, upper) as (major, minor) tuples from a PEP 440 specifier."""
    lower = upper = None
    for part in spec.split(","):
        part = part.strip()
        m = re.match(r"(>=|>|<=|<)\s*(\d+)\.(\d+)", part)
        if not m:
            continue
        op, major, minor = m.group(1), int(m.group(2)), int(m.group(3))
        if op in (">=", ">"):
            lower = (major, minor)
        else:
            upper = (major, minor)
    return lower, upper


class TestPythonRange(unittest.TestCase):
    def test_requires_python_is_the_agreed_range(self):
        self.assertEqual(_requires_python(), ">=3.8,<3.12",
                         "requires-python changed; update this test and re-run "
                         "the suite on the affected versions")

    def test_current_interpreter_is_supported(self):
        """The suite must never run on a version the package excludes."""
        lo, hi = _parse_boundaries(_requires_python())
        here = (sys.version_info.major, sys.version_info.minor)
        if lo is not None:
            self.assertGreaterEqual(here, lo,
                                    f"running on {here}, below declared {lo}")
        if hi is not None:
            self.assertLess(here, hi,
                            f"running on {here}, at or above declared {hi}")

    def test_pinned_interpreter_inside_declared_range(self):
        """uv provisions .python-version, so it must satisfy requires-python."""
        lo, hi = _parse_boundaries(_requires_python())
        pin = _pinned()
        self.assertRegex(pin, r"^\d+\.\d+$",
                         f".python-version should be 'X.Y', got {pin!r}")
        major, minor = (int(p) for p in pin.split("."))
        here = (major, minor)
        if lo is not None:
            self.assertGreaterEqual(here, lo,
                                    f"pinned {pin} is below requires-python {lo}")
        if hi is not None:
            self.assertLess(here, hi,
                            f"pinned {pin} is at or above requires-python {hi}")

    def test_lock_exists_and_records_the_range(self):
        """A committed uv.lock is what makes the target install reproducible."""
        lock = ROOT / "uv.lock"
        self.assertTrue(lock.is_file(), "uv.lock missing; run `uv lock`")
        text = lock.read_text()
        m = re.search(r'^requires-python\s*=\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(m, "uv.lock has no requires-python")
        # uv normalises ",<3.12" to ", <3.12"; compare the parts, not the string.
        lo, hi = _parse_boundaries(_requires_python())
        observed = m.group(1)
        self.assertIn(str(lo[0]) + "." + str(lo[1]), observed,
                      f"lock range {observed!r} does not match {lo}")
        self.assertIn(str(hi[0]) + "." + str(hi[1]), observed,
                      f"lock range {observed!r} does not match <{hi}")


class TestNoThirdPartyRuntimeDeps(unittest.TestCase):
    """The tool must install with no network access on the target machine."""

    def test_declared_dependencies_are_empty(self):
        text = PYPROJECT.read_text()
        m = re.search(r"^dependencies\s*=\s*\[(.*?)\]", text, re.M | re.S)
        self.assertIsNotNone(m, "dependencies field missing")
        self.assertEqual(m.group(1).strip(), "",
                         "runtime dependencies were added; the target machine "
                         "may have no PyPI access")


if __name__ == "__main__":
    unittest.main()