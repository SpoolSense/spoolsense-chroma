#!/usr/bin/env python3
"""Unit tests for the CAD parameters and the script helpers (stdlib only).

  python3 hardware/cad/test_cad.py
"""
import importlib
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


class ParamsTest(unittest.TestCase):
    def setUp(self):
        import params
        self.p = importlib.reload(params)

    def test_default_rules_pass(self):
        self.assertEqual(self.p.check_rules(), [])

    def test_stop_aperture_gives_8mm_view(self):
        self.assertAlmostEqual(self.p.D_stop, 4.83, delta=0.01)
        self.assertAlmostEqual(self.p.D_view_core, 8.0, delta=0.05)

    def test_lit_spot_along_led_axis(self):
        self.assertAlmostEqual(self.p.lit_x, 15.56, delta=0.01)

    def test_led_axis_is_45_degrees(self):
        x, y, z = self.p.led_axis(-1)
        self.assertAlmostEqual(x, -math.sqrt(0.5))
        self.assertAlmostEqual(z, math.sqrt(0.5))
        self.assertEqual(y, 0)

    def test_beam_radius_ends(self):
        self.assertAlmostEqual(self.p.beam_r(0), self.p.r_beam_spot)
        self.assertAlmostEqual(self.p.beam_r(self.p.L_led), self.p.r_beam_led)

    def test_low_stop_breaks_a3(self):
        # a stop only 6 mm up sits in the LED beams
        self.assertIn("A3", self.p.check_rules(z_stop=6.0))

    def test_led_too_close_breaks_a5(self):
        # a 20 mm LED star at 20 mm reaches the view void
        self.assertIn("A5", self.p.check_rules(L_led=20.0))

    def test_wide_beam_breaks_a2(self):
        self.assertIn("A2", self.p.check_rules(r_beam_spot=7.0))


class ScriptTest(unittest.TestCase):
    def test_repeated_feature_name_is_refused(self):
        import scb
        s = scb.Script()
        s.box("Block", length=1, width=1, height=1, center=[0, 0, 0])
        with self.assertRaises(ValueError):
            s.box("Block", length=1, width=1, height=1, center=[0, 0, 0])

    def test_params_become_parameters_add(self):
        import scb
        s = scb.Script()
        s.param("wall", "1.6 mm", "wall thickness")
        c = s.commands[0]
        self.assertEqual(c["command"], "parameters.add")
        self.assertEqual(c["params"]["name"], "wall")
        self.assertEqual(c["params"]["expression"], "1.6 mm")


if __name__ == "__main__":
    unittest.main(verbosity=1)
