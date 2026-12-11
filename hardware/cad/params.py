"""All fixture dimensions (mm) and the optical rules they must meet.

Sample plane is z = 0, the view axis is the z axis, the LED axes lie in the
XZ plane at 45 degrees. Values marked MEASURE are estimates: measure the real
part before printing the part that uses it.
"""
import math

C45 = math.cos(math.radians(45))

DEFAULTS = dict(
    # optics
    D_view=8.0,          # viewed spot on the sample (spec)
    H_sensor=42.0,       # sensor face height above the sample
    z_stop=14.0,         # field-stop height; the LED beams pass under it
    sensor_active=1.5,   # active sensor width, conservative for both sensors
    r_view_bottom=5.0,   # view void radius at the sample
    r_view_top=2.6,      # view void radius just under the stop
    L_led=32.0,          # LED emitting face to sample centre, along the 45 deg axis
    r_beam_led=3.0,      # beam void radius at the LED (emitter diagonal + margin)  MEASURE
    r_beam_spot=5.5,     # beam void radius at the sample, perpendicular to the axis
    star_d=20.0,         # LED star board diameter        MEASURE
    star_t=1.6,          # LED star board thickness       MEASURE
    # fits and cartridges
    fit=0.2,             # clearance per side for sliding fits
    cart_w=29.2,         # cartridge outer width (square)
    cart_h=12.0,         # cartridge outer height
    cart_floor=2.0,      # cartridge floor thickness
    h_face=4.9,          # sensor face above the cartridge floor bottom (both variants)
)

globals().update(DEFAULTS)

# Shuttle and frames
peg = 5.0                  # square locating peg, side
peg_len = 4.0
peg_offset = (0.0, -70.0)  # peg position relative to the view axis
peg2_offset = (0.0, 60.0)  # second peg (slotted hole along Y): holds rotation
peg2_slot = 7.0            # second hole length along Y
peg_slop = 0.1             # peg-to-hole clearance per side
tile = (25.0, 25.0, 3.0)
tile_cut = 6.0             # corner cut on the tile (room for the Ø3 key peg)
backing_t = 1.0
tile_proud = 0.2           # tile top stands this far above the frame top
key_peg_d = 3.0
key_hole_depth = 2.0       # blind key-peg hole under the tile pocket floor
ptfe_d = 20.0              # MEASURE
ptfe_t = 2.0               # MEASURE
chart_card = (57.2, 82.6, 1.0)  # ColorChecker Classic Mini card   MEASURE
patch_pitch = 13.0              # MEASURE
chart_rows, chart_cols = 4, 6

# Sensor boards (from vendor/README.md; the fit checks use the real STEP models)
BOARDS = {
    # holes: (x, y) in the cartridge frame (board face-down, sensor at the origin)
    "opt4048": dict(pcb=(25.40, 17.78), pcb_t=1.57, protrusion=0.60, hole_d=2.5,
                    tallest_under=2.96, pilot_d=2.1, post_od=4.0,
                    holes=[(-10.16, 6.34), (10.16, 6.34), (-10.16, -6.36), (10.16, -6.36)],
                    step="adafruit-opt4048.step",
                    sensor_face_step=(12.70, 8.88, 2.17)),
    "as7343": dict(pcb=(25.40, 25.40), pcb_t=1.51, protrusion=1.19, hole_d=3.1,
                   tallest_under=3.04, pilot_d=2.5, post_od=5.0,
                   holes=[(-10.16, 10.16), (10.16, 10.16), (-10.16, -10.16), (10.16, -10.16)],
                   step="sparkfun-as7343.step",
                   sensor_face_step=(0.0, 0.0, 2.70)),
}

# Cartridge details
wall = 1.6
collar_id, collar_od = 2.8, 4.6
collar_gap = 0.4           # collar top below the sensor face
slot_w = 8.0               # cable slot width
cap_t, lip_w, lip_d = 1.6, 1.2, 1.5
cap_size = (50.0, 36.0)    # cap covers the socket and screws to the head top
cap_screws = [(-23.0, 0.0), (23.0, 0.0)]   # M3, clear of the cable slot and LED bores

# Heat-set inserts (typical Ruthex sizes; check the pack you buy). hole = printed hole
INSERTS = {"M3": dict(hole=4.0, length=5.7, depth=6.5),
           "M2.5": dict(hole=3.6, length=4.0, depth=5.0)}
key_chamfer = 3.0

# LED: Nichia NVSW519A, R9080 rank (Ra >= 90, R9 >= 80), sm503 = 5000 K (Shane's choice)
# Outline from Nichia STS-DA1-6102D, tolerance +-0.2
LED_519A = dict(base=3.5, base_t=0.77, dome_d=3.1, height=2.35)

# Head
head_w = 66.0              # along X (LED axis)
wall_s = 3.2               # socket wall
relief_d, relief_t = 17.5, 1.6   # pocket under the star for its pads and emitter
groove_d, groove_r = 2.8, 10.8   # wire grooves along the LED bore, at +-Y
tube_d = 8.0               # baffle tube bore
ring_d = 5.5               # baffle ring bore
retainer_len = 20.0


def tile_pocket_depth():
    return tile[2] + backing_t - tile_proud


def key_peg_xy(corner_x, corner_y):
    """Key-peg centre in the incircle of the tile's cut corner (pocket corner at (cx, cy))."""
    r = tile_cut * (2 - 2 ** 0.5) / 2
    return (corner_x - math.copysign(r, corner_x), corner_y - math.copysign(r, corner_y))


def post_h(name, **over):
    v = dict(DEFAULTS, **over)
    return v["h_face"] - v["cart_floor"] + BOARDS[name]["protrusion"]


def derive(**over):
    """Derived values for the defaults, or for the defaults with overrides."""
    v = dict(DEFAULTS, **over)
    H, zs, sa = v["H_sensor"], v["z_stop"], v["sensor_active"]
    v["D_stop"] = (v["D_view"] - sa * zs / (H - zs)) * (H - zs) / H
    v["D_view_core"] = v["D_stop"] * H / (H - zs) + sa * zs / (H - zs)
    v["lit_x"] = 2 * v["r_beam_spot"] / C45
    return v


def _beam_r(v, s):
    return v["r_beam_spot"] + (v["r_beam_led"] - v["r_beam_spot"]) * s / v["L_led"]


def check_rules(**over):
    """Names of the rules that fail (empty list: all pass)."""
    v = derive(**over)
    failed = []
    # A1: the stop aperture gives the wanted view spot
    if abs(v["D_view_core"] - v["D_view"]) >= 0.05:
        failed.append("A1")
    # A2: lit spot along the LED axis is 14-16 mm
    if not 14.0 <= v["lit_x"] <= 16.0:
        failed.append("A2")
    # A3: at the stop height, the beam void is at least 2 mm from the view void
    zs = v["z_stop"]
    s = zs / C45
    x_inner = zs - _beam_r(v, s) / C45
    if x_inner - v["r_view_top"] < 2.0:
        failed.append("A3")
    # A4: specular reflection (45 deg, plus beam spread) cannot reach the sensor
    accept = math.degrees(math.atan((v["D_stop"] + v["sensor_active"]) / 2 / (v["H_sensor"] - zs)))
    spread = math.degrees(math.atan((v["r_beam_spot"] - v["r_beam_led"]) / v["L_led"]))
    if accept >= 45.0 - spread:
        failed.append("A4")
    # A5: the LED pocket stays at least 2 mm outside the widest part of the view void
    r_pocket = v["star_d"] / 2 + v["fit"]
    if (v["L_led"] - r_pocket) * C45 < v["r_view_bottom"] + 2.0:
        failed.append("A5")
    # A6: posts leave room for the tallest part under each board
    if any(post_h(n, **over) < b["tallest_under"] + 0.3 for n, b in BOARDS.items()):
        failed.append("A6")
    # A7: both cartridges put the sensor face at the same height
    faces = [v["cart_floor"] + post_h(n, **over) - b["protrusion"] for n, b in BOARDS.items()]
    if max(faces) - min(faces) >= 0.05:
        failed.append("A7")
    # A8: the LED bore stays 1 mm clear of the cartridge socket wall
    x0 = v["cart_w"] / 2 + v["fit"] + wall_s
    z0 = v["H_sensor"] - v["h_face"]
    r_bore = v["star_d"] / 2 + v["fit"]
    if (x0 + z0) * C45 >= v["L_led"] and (z0 - x0) * C45 - r_bore < 1.0:
        failed.append("A8")
    # A9: the tile stands tile_proud above the frame top
    if abs(tile[2] + backing_t - tile_pocket_depth() - tile_proud) > 1e-9:
        failed.append("A9")
    # A10: at least 3 mm of wall between neighbouring peg holes
    if over.get("patch_pitch", patch_pitch) - (peg + 2 * 0.1) < 3.0:
        failed.append("A10")
    # the key peg fits in the incircle of the tile's cut corner
    if key_peg_d > tile_cut * (2 - 2 ** 0.5) - 0.2:
        failed.append("A11")
    # A12: shuttle rotation moves the view spot by at most 0.5 mm
    p2 = over.get("peg2_offset", peg2_offset)
    lever = math.hypot(*peg_offset)
    if p2 is None:
        theta = math.asin((peg + 2 * peg_slop) / (peg * 2 ** 0.5)) - math.radians(45)
        err = theta * lever
    else:
        sep = math.hypot(p2[0] - peg_offset[0], p2[1] - peg_offset[1])
        err = math.atan(4 * peg_slop / sep) * max(lever, math.hypot(*p2)) + peg_slop
    if err > 0.5:
        failed.append("A12")
    return failed


_d = derive()
D_stop = _d["D_stop"]
D_view_core = _d["D_view_core"]
lit_x = _d["lit_x"]


def beam_r(s):
    """Beam void radius at distance s from the sample centre, along the LED axis."""
    return _beam_r(DEFAULTS, s)


def led_axis(side):
    """Unit vector from the sample centre to the LED; side is -1 or +1."""
    return (side * C45, 0, C45)
