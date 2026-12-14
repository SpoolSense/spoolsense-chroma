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


class HoldersTest(unittest.TestCase):
    def test_close_holes_break_a10(self):
        import params
        self.assertIn("A10", params.check_rules(patch_pitch=8.0))

    def test_tile_stands_proud_by_tile_proud(self):
        import params
        self.assertAlmostEqual(params.tile[2] + params.backing_t - params.tile_pocket_depth(),
                               params.tile_proud)

    def test_tile_prints_on_its_minus_y_edge_so_layers_run_along_x(self):
        from parts import tile
        faces = [c["params"] for c in tile.build("T001").commands if c["command"] == "body.print_face"]
        self.assertEqual(len(faces), 1)
        self.assertEqual(faces[0]["body"], "Tile")
        self.assertAlmostEqual(faces[0]["point"][1], -params_tile_half())

    def test_chart_holes_sit_at_patch_plus_peg_offset(self):
        import params
        from parts import frame_chart
        holes = frame_chart.peg_holes()
        self.assertEqual(len(holes), params.chart_rows * params.chart_cols)
        px, py = frame_chart.patch_centres()[0]
        self.assertEqual(holes[0], (px + params.peg_offset[0], py + params.peg_offset[1]))

    def test_bodies(self):
        from parts import shuttle, frame_tiles, frame_chart, inserts, tile
        got = set()
        for b in (shuttle.build(), frame_tiles.build(), frame_chart.build(), inserts.build(), tile.build("T001")):
            got |= {c["params"].get("body_name") for c in b.commands} - {None}
        self.assertEqual(got, {"Shuttle", "FrameTiles", "FrameChart", "BackingBlack",
                               "BackingWhite", "KeyPeg", "Tile"})


def head_half_depth():
    from parts import head
    return head.head_d / 2 + 0.2


def params_tile_half():
    import params
    return params.tile[1] / 2


class PrintTest(unittest.TestCase):
    def test_every_printed_body_has_a_print_face(self):
        import check
        import prints
        for name, (gen, _, _) in check.PARTS.items():
            bodies = {c["params"].get("body_name") for c in gen().commands} - {None}
            missing = bodies - set(prints.PRINT_FACES)
            self.assertFalse(missing, f"{name}: no print face for {missing}")

    def test_shuttle_prints_on_its_top_so_the_peg_points_up(self):
        import prints
        from parts import shuttle
        self.assertAlmostEqual(prints.PRINT_FACES["Shuttle"][2], shuttle.SLEEVE_H)
        # the point must be on the sleeve wall, not in its bore
        self.assertGreater(abs(prints.PRINT_FACES["Shuttle"][1]), head_half_depth())
        self.assertAlmostEqual(shuttle.ARM_T, shuttle.SLEEVE_H)

    def test_assembly_has_every_part(self):
        from parts import assembly
        bodies = {c["params"].get("body_name") for c in assembly.build().commands} - {None}
        for b in ("Head", "Cartridge", "Cap", "Shuttle", "FrameTiles", "Tile", "StarL", "StarR"):
            self.assertIn(b, bodies)


class ReviewFixTest(unittest.TestCase):
    def test_key_peg_rests_on_a_blind_hole_below_the_tile_top(self):
        import params
        from parts import frame_tiles, inserts
        floor = frame_tiles.key_hole_floor_z()
        self.assertGreater(floor, -frame_tiles.thickness() + 1.0)   # blind, at least 1 mm under it
        self.assertLessEqual(floor + inserts.key_peg_len(), -0.2)   # peg top under the frame top
        self.assertLess(floor + inserts.key_peg_len(), params.tile_proud)

    def test_head_cable_slot_stays_clear_of_the_led_bore(self):
        import params
        from parts import head
        # right LED bore: points with s >= L_led and (z - x)*cos45 <= r_bore
        r_bore = params.star_d / 2 + params.fit
        gap = (head.slot_lo_z - head.slot_x1) * params.C45 - r_bore
        self.assertGreaterEqual(gap, 1.0)

    def test_one_peg_breaks_a12_rotation(self):
        import params
        self.assertNotIn("A12", params.check_rules())
        self.assertIn("A12", params.check_rules(peg2_offset=None))

    def test_unknown_check_name_fails(self):
        import check
        self.assertNotEqual(check.main(["haed"]), 0)


class EboxTest(unittest.TestCase):
    def test_box_on_the_head_clears_the_shuttle_and_fits_the_head(self):
        from parts import ebox, head, shuttle
        self.assertGreaterEqual(head.EBOX_BOTTOM_Z, shuttle.SLEEVE_H + 0.5)
        self.assertLessEqual(head.EBOX_BOTTOM_Z + ebox.OUTER[1], head.head_h)


class WiringTest(unittest.TestCase):
    def test_box_has_a_left_wire_hole_and_lid_screws(self):
        from parts import ebox
        names = {c["params"].get("name") for c in ebox.build("E").commands}
        self.assertIn("EWireHoleL", names)
        self.assertTrue({"ELidScrewHole1", "ELidScrewHole2", "ELidBoss1", "ELidBoss2"} <= names)

    def test_head_has_a_pilot_for_each_wire_clip(self):
        from parts import head
        names = {c["params"].get("name") for c in head.build().commands}
        self.assertTrue({"ClipPilotL", "ClipPilotR"} <= names)

    def test_clip_part_makes_two_clips(self):
        from parts import clips
        bodies = {c["params"].get("body_name") for c in clips.build().commands} - {None}
        self.assertEqual(bodies, {"ClipL", "ClipR"})


class HardwareTest(unittest.TestCase):
    def test_cartridge_cap_screws_to_the_head(self):
        from parts import cartridge, head
        names = {c["params"].get("name") for c in cartridge.build("opt4048").commands}
        self.assertTrue({"CapScrewHole1", "CapScrewHole2", "CapCableNotch"} <= names)
        names = {c["params"].get("name") for c in head.build().commands}
        self.assertTrue({"CapInsert1", "CapInsert2"} <= names)

    def test_hardware_list_counts(self):
        import hardware
        c = hardware.bom()
        self.assertEqual(c["M3 x 10 pan head, self-tapping for plastic"], 2)      # clips
        self.assertEqual(c["M3 x 8 pan head machine screw"], 2)                   # box to head
        self.assertEqual(c["M3 x 6 pan head machine screw"], 2)                   # cartridge cap
        self.assertEqual(c["M2.5 x 8 pan head machine screw"], 2)                 # box lid
        self.assertEqual(c["M2.5 x 6 pan head, self-tapping for plastic"], 4)     # OPT4048
        self.assertEqual(c["M3 x 6 pan head, self-tapping for plastic"], 4)       # AS7343
        self.assertEqual(c["M2 x 5 pan head, self-tapping for plastic"], 4)       # driver board
        self.assertEqual(c["M3 heat-set insert"], 4)
        self.assertEqual(c["M2.5 heat-set insert"], 2)

    def test_insert_holes_in_head_and_box(self):
        from parts import ebox, head
        names = {c["params"].get("name") for c in head.build().commands}
        self.assertTrue({"CapInsert1", "CapInsert2", "EboxInsert1", "EboxInsert2"} <= names)
        names = {c["params"].get("name") for c in ebox.build("E").commands}
        self.assertTrue({"ELidInsert1", "ELidInsert2"} <= names)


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
