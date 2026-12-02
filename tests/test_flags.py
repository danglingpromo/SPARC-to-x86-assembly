import unittest

from f77port.flags import translate, AUDIT_FLAGS


class TestFlagTranslation(unittest.TestCase):
    def test_original_sc42_flags(self):
        """The exact flags from the real build: -g -O -KPIC -DSYSV."""
        tr = translate(["-g", "-O", "-KPIC", "-DSYSV"])
        joined = " ".join(tr.gfortran_flags)
        # audit essentials present
        for needed in ("-O1", "-ffp-contract=off", "-mp=sse".replace("mp", "mfpmath"),
                       "-march=x86-64", "-std=legacy", "-fno-automatic",
                       "-finit-local-zero", "-ffixed-line-length-none"):
            self.assertIn(needed, joined, f"missing {needed}")
        self.assertIn("-fPIC", joined)
        self.assertIn("-DSYSV", joined)
        self.assertEqual(tr.errors, [])

    def test_solaris9_xarch_v9_sets_sparc_mode(self):
        """-xarch=v9 is what makes Solaris 9 emit 64-bit UltraSPARC code."""
        tr = translate(["-g", "-O", "-KPIC", "-DSYSV", "-xarch=v9"])
        self.assertEqual(tr.sparc_mode, "v9")
        # it is a SPARC ISA selector, so it must be dropped, not passed on
        self.assertNotIn("-xarch=v9", tr.gfortran_flags)
        self.assertFalse(any("unrecognised" in w for w in tr.warnings))

    def test_xarch_v9_variants_all_map(self):
        for isa in ("v9", "v9a", "v9b"):
            self.assertEqual(translate([f"-xarch={isa}"]).sparc_mode, "v9", isa)
        for isa in ("v8plus", "v8plusa", "v8plusb"):
            self.assertEqual(translate([f"-xarch={isa}"]).sparc_mode, "v8plus", isa)
        self.assertEqual(translate(["-xarch=v8"]).sparc_mode, "v8")

    def test_xarch_unknown_value_warns(self):
        tr = translate(["-xarch=nonsense"])
        self.assertIsNone(tr.sparc_mode)
        self.assertTrue(any("-xarch=nonsense" in w for w in tr.warnings))

    def test_other_machine_selectors_dropped_not_unrecognised(self):
        """-xtarget/-xchip/-xcache take =value too; exact-token matching missed them."""
        for flag in ("-xtarget=native", "-xchip=ultra3", "-xcache=16/32/4:8192/4/1"):
            tr = translate(["-O", flag])
            self.assertNotIn(flag, tr.gfortran_flags, flag)
            self.assertFalse(any("unrecognised" in w for w in tr.warnings), flag)
            self.assertTrue(any(flag in w for w in tr.warnings), flag)

    def test_sun_studio_libs_dropped(self):
        """-lfsu/-lfui are Sun Studio defaults with no glibc counterpart."""
        for lib in ("-lfsu", "-lfui", "-lmopt"):
            tr = translate(["-O", lib])
            self.assertNotIn(lib, tr.gfortran_flags, lib)
            self.assertTrue(any(lib in w for w in tr.warnings), lib)

    def test_audit_defaults_exact(self):
        tr = translate([])
        self.assertEqual(tr.gfortran_flags, AUDIT_FLAGS)
        self.assertIsNone(tr.sparc_mode)

    def test_no_fast_math_ever(self):
        tr = translate(["-fast", "-O3"])
        joined = " ".join(tr.gfortran_flags)
        self.assertNotIn("-ffast-math", joined)
        self.assertTrue(any("-fast" in w for w in tr.warnings))
        self.assertNotIn("-funsafe-math-optimizations", joined)

    def test_r8_maps_and_warns(self):
        tr = translate(["-r8"])
        self.assertIn("-fdefault-real-8", tr.gfortran_flags)
        self.assertTrue(any("fdefault-real-8" in w for w in tr.warnings))

    def test_i8_maps_and_warns(self):
        tr = translate(["-i8"])
        self.assertIn("-fdefault-integer-8", tr.gfortran_flags)
        self.assertTrue(any("fdefault-integer-8" in w for w in tr.warnings))

    def test_sun_only_libs_dropped(self):
        tr = translate(["-lU77", "-lsunmath", "-lsocket", "-lnsl"])
        joined = " ".join(tr.gfortran_flags)
        for lib in ("-lU77", "-lsunmath", "-lsocket", "-lnsl"):
            self.assertNotIn(lib, joined)
        self.assertGreaterEqual(len(tr.warnings), 3)

    def test_sparc_only_flags_warn(self):
        tr = translate(["-xvector", "-xarch=v9", "-xtarget=native", "-xipo"])
        joined = " ".join(tr.gfortran_flags)
        self.assertNotIn("-xvector", joined)
        self.assertNotIn("-xarch", joined)
        self.assertGreaterEqual(len(tr.warnings), 4)

    def test_keep_user_include(self):
        tr = translate(["-I/opt/inc", "-DFOO=1"])
        self.assertIn("-I/opt/inc", tr.gfortran_flags)
        self.assertIn("-DFOO=1", tr.gfortran_flags)

    def test_fast_mode_differs(self):
        tr = translate(["-O2"], audit=False)
        joined = " ".join(tr.gfortran_flags)
        self.assertIn("-march=native", joined)
        self.assertNotIn("-ffp-contract=off", joined)


if __name__ == "__main__":
    unittest.main()