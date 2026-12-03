"""Sun f77 -> gfortran flag translation.

The audit set is the only set under which the tool's guarantee is reachable, so
most of these tests assert that a Sun flag which cannot be translated is
*dropped and warned about* rather than passed through to gcc.
"""

from __future__ import annotations

import pytest

from f77port.flags import AUDIT_FLAGS, translate


def joined(tr):
    return " ".join(tr.gfortran_flags)


def warns_about(tr, needle):
    return any(needle in w for w in tr.warnings)


def test_original_sc42_flags():
    """The exact flags from the real build: -g -O -KPIC -DSYSV."""
    tr = translate(["-g", "-O", "-KPIC", "-DSYSV"])
    for needed in ("-O1", "-ffp-contract=off", "-mfpmath=sse", "-march=x86-64",
                   "-std=legacy", "-fno-automatic", "-finit-local-zero",
                   "-ffixed-line-length-none", "-fPIC", "-DSYSV"):
        assert needed in joined(tr), f"missing {needed}"
    assert tr.errors == []


def test_solaris9_xarch_sets_sparc_mode():
    """-xarch=v9 is what makes Solaris 9 emit 64-bit UltraSPARC code."""
    tr = translate(["-g", "-O", "-KPIC", "-DSYSV", "-xarch=v9"])
    assert tr.sparc_mode == "v9"
    assert "-xarch=v9" not in tr.gfortran_flags
    assert not warns_about(tr, "unrecognised")


@pytest.mark.parametrize("spelling", [
    "-pic", "-PIC", "-KPIC", "-Kpic",
])
def test_every_sun_pic_spelling_reaches_the_x86_build(spelling):
    """The Sun PIC spellings map to -fPIC."""
    tr = translate(["-g", "-O", spelling, "-DSYSV"])
    assert "-fPIC" in tr.gfortran_flags
    assert not warns_about(tr, "unrecognised")
    assert tr.errors == []


@pytest.mark.parametrize("spelling", ["-fPIC", "-fpic"])
def test_gfortran_pic_spelling_is_rejected(spelling):
    """-fPIC/-fpic are gfortran syntax, not Sun f77 syntax.

    They are not in the Sun flag vocabulary, so accepting them would mean the
    tool silently honoured a flag the reference build never saw. An unsupported
    flag is an error: the caller must know the translation did not cover it.
    """
    tr = translate(["-g", "-O", spelling, "-DSYSV"])
    assert "-fPIC" not in tr.gfortran_flags
    assert any(spelling in e for e in tr.errors)


@pytest.mark.parametrize("isa,expect", [
    ("v9", "v9"), ("v9a", "v9"), ("v9b", "v9"),
    ("v8plus", "v8plus"), ("v8plusa", "v8plus"), ("v8plusb", "v8plus"),
    ("v8", "v8"),
])
def test_xarch_variants_map(isa, expect):
    assert translate([f"-xarch={isa}"]).sparc_mode == expect


def test_xarch_unknown_value_warns():
    tr = translate(["-xarch=nonsense"])
    assert tr.sparc_mode is None
    assert warns_about(tr, "-xarch=nonsense")


@pytest.mark.parametrize("flag", ["-xtarget=native", "-xchip=ultra3",
                                  "-xcache=16/32/4:8192/4/1"])
def test_other_machine_selectors_dropped(flag):
    """-xtarget/-xchip/-xcache take =value; exact-token matching missed them."""
    tr = translate(["-O", flag])
    assert flag not in tr.gfortran_flags
    assert not warns_about(tr, "unrecognised")
    assert warns_about(tr, flag)


@pytest.mark.parametrize("lib", ["-lfsu", "-lfui", "-lmopt"])
def test_sun_studio_libs_dropped(lib):
    """Sun Studio defaults with no glibc counterpart."""
    tr = translate(["-O", lib])
    assert lib not in tr.gfortran_flags
    assert warns_about(tr, lib)


def test_audit_defaults_exact():
    tr = translate([])
    assert tr.gfortran_flags == AUDIT_FLAGS
    assert tr.sparc_mode is None


@pytest.mark.parametrize("sun", [["-fast", "-O3"]])
def test_no_fast_math_ever(sun):
    tr = translate(sun)
    assert "-ffast-math" not in joined(tr)
    assert "-funsafe-math-optimizations" not in joined(tr)
    assert warns_about(tr, "-fast")


def test_no_fast_math_ever_single():
    """-fast alone must never become -ffast-math."""
    tr = translate(["-fast"])
    assert "-ffast-math" not in joined(tr)
    assert warns_about(tr, "-fast")


@pytest.mark.parametrize("sun,gflag", [
    (["-r8"], "-fdefault-real-8"),
    (["-i8"], "-fdefault-integer-8"),
])
def test_size_flags_map_and_warn(sun, gflag):
    tr = translate(sun)
    assert gflag in tr.gfortran_flags
    assert warns_about(tr, gflag.split("-fdefault-")[1])


def test_sun_only_libs_dropped():
    libs = ["-lU77", "-lsunmath", "-lsocket", "-lnsl"]
    tr = translate(libs)
    for lib in libs:
        assert lib not in joined(tr)
    assert len(tr.warnings) >= 3


def test_sparc_only_flags_warn():
    tr = translate(["-xvector", "-xarch=v9", "-xtarget=native", "-xipo"])
    assert "-xvector" not in joined(tr)
    assert "-xarch" not in joined(tr)
    assert len(tr.warnings) >= 4


def test_user_include_kept():
    tr = translate(["-I/opt/inc", "-DFOO=1"])
    assert "-I/opt/inc" in tr.gfortran_flags
    assert "-DFOO=1" in tr.gfortran_flags


def test_fast_mode_differs():
    tr = translate(["-O2"], audit=False)
    assert "-march=native" in joined(tr)
    assert "-ffp-contract=off" not in joined(tr)


def test_passthrough_arg_forms_kept():
    """-I dir / -D NAME=1 as separate tokens must survive, not be dropped."""
    tr = translate(["-I", "/opt/inc", "-D", "FOO=1", "-U", "BAR"])
    joined_flags = " ".join(tr.gfortran_flags)
    assert "/opt/inc" in joined_flags
    assert "FOO=1" in joined_flags
    assert "BAR" in joined_flags
    assert not warns_about(tr, "unrecognised")
    assert tr.errors == []
