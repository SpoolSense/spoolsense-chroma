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


class CartridgeTest(unittest.TestCase):
    def test_short_posts_break_a6(self):
        import params
        self.assertIn("A6", params.check_rules(h_face=4.0))

    def test_post_heights_put_both_sensors_at_h_face(self):
        import params
        self.assertAlmostEqual(params.post_h("opt4048"), 3.50, places=2)
        self.assertAlmostEqual(params.post_h("as7343"), 4.09, places=2)

    def test_board_matrix_puts_sensor_face_at_h_face(self):
        import params
        from parts import cartridge
        for name, face in (("opt4048", (12.70, 8.88, 2.17)), ("as7343", (0.0, 0.0, 2.70))):
            m = cartridge.board_matrix(name)
            x, y, z = face
            out = [m[r * 4] * x + m[r * 4 + 1] * y + m[r * 4 + 2] * z + m[r * 4 + 3] for r in range(3)]
            self.assertAlmostEqual(out[0], 0.0, places=2)
            self.assertAlmostEqual(out[1], 0.0, places=2)
            self.assertAlmostEqual(out[2], params.h_face, places=2)

    def test_build_makes_cartridge_and_cap_bodies(self):
        from parts import cartridge
        s = cartridge.build("opt4048")
        bodies = {c["params"].get("body_name") for c in s.commands} - {None}
        self.assertEqual(bodies, {"Cartridge", "Cap"})


class HeadTest(unittest.TestCase):
    def test_socket_floor_puts_sensor_at_h_sensor(self):
        import params
        from parts import head
        self.assertAlmostEqual(head.socket_floor_z + params.h_face, params.H_sensor)

    def test_head_size(self):
        from parts import head
        x, y, z = head.head_size()
        self.assertAlmostEqual(x, 66.0)
        self.assertAlmostEqual(y, 36.0)
        self.assertAlmostEqual(z, 49.1)

    def test_led_bore_near_socket_breaks_a8(self):
        import params
        self.assertIn("A8", params.check_rules(L_led=26.0, star_d=26.0))

    def test_build_makes_head_body(self):
        from parts import head, led_cap
        bodies = {c["params"].get("body_name") for c in head.build().commands} - {None}
        self.assertEqual(bodies, {"Head"})
        bodies = {c["params"].get("body_name") for c in led_cap.build().commands} - {None}
        self.assertEqual(bodies, {"LedRetainer"})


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
