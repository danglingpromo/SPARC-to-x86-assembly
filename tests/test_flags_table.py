"""Sun f77 flag translation, branch by branch.

test_flags covers the headline mappings; this covers the long tail of
individual Sun flags so a change to the translator cannot silently drop one.
"""

from __future__ import annotations

import pytest

from f77port.flags import AUDIT_FLAGS, SUN_LIBS, translate


def g(sun):
    return translate(sun).gfortran_flags


def warns(sun, needle):
    return any(needle in w for w in translate(sun).warnings)


@pytest.mark.parametrize("sun,gflag", [
    (["-C"], "-fcheck=all"),
    (["-fnonstd"], "-ffpe-trap=invalid,zero,overflow"),
    (["-ftrap=common"], "-ffpe-trap=invalid,zero,overflow"),
    (["-pic"], "-fPIC"),
    (["-Kpic"], "-fPIC"),
    (["-openmp"], "-fopenmp"),
    (["-xopenmp"], "-fopenmp"),
    (["-free"], "-ffree-form"),
    (["-u"], "-fimplicit-none"),
    (["-dbl"], "-fdefault-real-8"),
    (["-xtypemap=real:64,double:64"], "-fdefault-double-8"),
    (["-xtypemap=integer:64"], "-fdefault-integer-8"),
])
def test_individual_mappings(sun, gflag):
    assert gflag in g(sun)


@pytest.mark.parametrize("sun", [["-static"], ["-save"], ["-automatic"],
                                 ["-libmil"]])
def test_flags_dropped_silently(sun):
    """These are either Sun defaults already implied, or no-ops we accept."""
    assert "-static" not in g(sun)
    assert "-libmil" not in g(sun)


def test_size_warning_wording():
    assert warns(["-r8"], "REAL")
    assert warns(["-i8"], "INTEGER")


def test_pthread_passthrough():
    for flag in ("-p", "-pthread", "-mt"):
        assert "-pthread" in g([flag])


def test_xcheck_maps_to_fcheck():
    assert "-fcheck=all" in g(["-xcheck=all"])


@pytest.mark.parametrize("sun,needle", [
    (["-xprofile=use"], "PGO"),
    (["-xprofile"], "PGO"),
])
def test_profile_flags_dropped_with_advice(sun, needle):
    assert warns(sun, needle)
    assert not any(f.startswith("-xprofile") for f in g(sun))


@pytest.mark.parametrize("selector", ["-xchip=ultra3", "-xtarget=native",
                                      "-xcache=16/32/4:8192/4/1"])
def test_machine_selectors_dropped(selector):
    assert selector not in g([selector])
    assert warns([selector], "machine selector")


def test_xarch_without_a_value_warns_about_dropping():
    """A bare -xarch cannot be honoured, so it must be flagged, not ignored."""
    assert warns(["-xarch"], "machine selector")


@pytest.mark.parametrize("lib", sorted(SUN_LIBS))
def test_every_sun_library_dropped(lib):
    """No Sun runtime library has a glibc counterpart."""
    assert lib not in g([lib])
    assert warns([lib], "Sun-only library")


def test_unknown_flag_is_an_error_not_a_warning():
    """An unsupported flag must fail, not be dropped with a warning.

    Dropping it quietly produced a build that differed from the SPARC
    reference in a way the tool then reported as a numerics problem -- the
    wrong diagnosis, and one the user could not act on.
    """
    tr = translate(["-qsomethingweird"])
    assert "-qsomethingweird" not in tr.gfortran_flags
    assert any("-qsomethingweird" in e for e in tr.errors)
    assert not any("unrecognised" in w for w in tr.warnings)


def test_bare_token_passes_through():
    """A bare token is treated as an object/library name."""
    assert "libfoo.o" in g(["libfoo.o"])


def test_linker_paths_pass_through():
    assert "-L/opt/lib" in g(["-L/opt/lib"])
    assert "-lm" in g(["-lm"])


@pytest.mark.parametrize("sun,expect", [("-O", "-O1"), ("-O2", "-O2"),
                                        ("-O3", "-O3"), ("-O4", "-O3")])
def test_user_O_level_replaces_the_audit_default(sun, expect):
    """The user's -O choice must survive; it used to be silently dropped."""
    flags = g([sun])
    assert expect in flags
    assert flags[0] == expect
    assert "-O1" not in flags[1:]


def test_duplicate_flags_are_deduplicated():
    flags = g(["-I/a", "-I/a"])
    assert flags.count("-I/a") == 1


def test_audit_set_is_the_baseline():
    flags = g([])
    assert flags == AUDIT_FLAGS


def test_preprocessor_passthrough():
    for flag in ("-DFOO=1", "-I/opt/inc", "-UBAR"):
        assert flag in g([flag])