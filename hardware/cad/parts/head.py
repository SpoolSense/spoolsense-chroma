"""Measuring head: 45/0 optics, cartridge socket on top.
Origin on the view axis, bottom face (the sample plane) at z = 0. Body: Head."""
import math

import params as P
import scb
from parts import cartridge

socket_floor_z = P.H_sensor - P.h_face
socket_w = P.cart_w + 2 * P.fit
head_d = socket_w + 2 * P.wall_s
head_h = socket_floor_z + P.cart_h
slot_lo_z = socket_floor_z + P.cart_floor
slot_x1 = socket_w / 2 + P.wall_s + 2.0   # the cable leaves upwards, 2 mm past the socket wall


EBOX_BOTTOM_Z = 13.0   # above the shuttle sleeve and its rear arm (12 tall)


def ebox_matrix():
    """Electronics box frame to head frame: turned -90 deg about X, so the box floor
    lies on the head's back face (+Y), its lower edge at EBOX_BOTTOM_Z."""
    from parts import ebox
    return [1, 0, 0, 0.0,
            0, 0, 1, head_d / 2,
            0, -1, 0, EBOX_BOTTOM_Z + ebox.OUTER[1] / 2]


def ebox_screws_world():
    from parts import ebox
    m = ebox_matrix()
    out = []
    for bx, by in ebox.SCREWS:
        out.append((m[0] * bx + m[3], m[8] * bx + m[9] * by + m[11]))
    return out


def head_size():
    return (P.head_w, head_d, head_h)


def _pt(side, s, n=0.0):
    """Point at distance s along the LED axis, moved n along the in-plane normal."""
    ax, _, az = P.led_axis(side)
    nx, nz = -side * P.C45, P.C45  # unit normal in the XZ plane, pointing up and inwards
    return [round(ax * s + nx * n, 4), 0.0, round(az * s + nz * n, 4)]


def build(s=None):
    s = s or scb.Script()
    s.box("Block", body_name="Head", length=P.head_w, width=head_d, height=head_h,
          center=[0, 0, head_h / 2])
    # view void under the stop, then the stop aperture
    s.cone_axis("ViewVoid", [0, 0, -1], [0, 0, 1], P.r_view_bottom + 0.1 * 1, P.r_view_top,
                P.z_stop + 1, "cut", targets=["Head"])
    s.cylinder("Stop", diameter=P.D_stop, height=1.2, base=[0, 0, P.z_stop - 0.1],
               operation="cut", targets=["Head"])
    # baffle tube from the stop to the socket floor, with two rings
    tube_lo = P.z_stop + 1.0
    s.cylinder("Tube", diameter=P.tube_d, height=socket_floor_z - tube_lo + 0.5,
               base=[0, 0, tube_lo], operation="cut", targets=["Head"])
    span = socket_floor_z - tube_lo
    for i in (1, 2):
        z = tube_lo + span * i / 3
        under = (P.tube_d - P.ring_d) / 2  # 45 deg underside height
        s.cylinder(f"Ring{i}", diameter=P.tube_d + 0.6, height=under + 1.0, base=[0, 0, z],
                   operation="join", targets=["Head"])
        s.cylinder(f"RingBore{i}", diameter=P.ring_d, height=under + 2.0, base=[0, 0, z - 0.5],
                   operation="cut", targets=["Head"])
        s.cone_axis(f"RingUnder{i}", [0, 0, z - 0.01], [0, 0, 1], P.tube_d / 2 + 0.3, P.ring_d / 2,
                    under + 0.3 + 0.01, "cut", targets=["Head"])
    # LED beams, star seats and bores
    for side, tag in ((-1, "L"), (1, "R")):
        axis = list(P.led_axis(side))
        r0 = P.beam_r(-2.0)
        s.cone_axis(f"Beam{tag}", _pt(side, -2.0), axis, r0, P.r_beam_led, P.L_led + 2.0 - P.relief_t + 0.5,
                    "cut", targets=["Head"])
        s.cylinder(f"StarRelief{tag}", diameter=P.relief_d, height=P.relief_t + 0.5,
                   base=_pt(side, P.L_led - P.relief_t), axis=axis, operation="cut", targets=["Head"])
        for sy in (-1, 1):
            g = _pt(side, P.L_led - P.relief_t)
            g[1] = sy * P.groove_r
            s.cylinder(f"WireGroove{tag}{'P' if sy > 0 else 'M'}", diameter=P.groove_d, height=60.0,
                       base=g, axis=axis, operation="cut", targets=["Head"])
        s.cylinder(f"LedBore{tag}", diameter=P.star_d + 2 * P.fit, height=60.0,
                   base=_pt(side, P.L_led), axis=axis, operation="cut", targets=["Head"])
    # cartridge socket with its key, and the cable slot on +X
    s.box("Socket", length=socket_w, width=socket_w, height=P.cart_h + 1,
          center=[0, 0, socket_floor_z + (P.cart_h + 1) / 2], operation="cut", targets=["Head"])
    a = P.key_chamfer - 2 * P.fit
    c = -socket_w / 2
    s.cmd("sketch.create", plane="XY", offset=socket_floor_z - 0.5, name="KeySketch")
    s.cmd("sketch.line", points=[[c, c], [c + a, c], [c, c + a]], closed=True)
    s.cmd("sketch.finish")
    s.cmd("solid.extrude", distance=P.cart_h + 0.5, operation="join", name="SocketKey", targets=["Head"])
    # cable slot: through the +X socket wall, open to the top only (it must not
    # reach the right LED bore, or LED light gets behind the board)
    x0 = socket_w / 2 - 1.0
    s.box("HeadCableSlot", length=slot_x1 - x0, width=P.slot_w, height=head_h - slot_lo_z + 1,
          center=[(x0 + slot_x1) / 2, 0, slot_lo_z + (head_h - slot_lo_z + 1) / 2],
          operation="cut", targets=["Head"])
    # cartridge cap: two M3 pilots in the head top
    ins = P.INSERTS["M3"]
    for i, (sx, sy) in enumerate(P.cap_screws, 1):
        s.cylinder(f"CapInsert{i}", diameter=ins["hole"], height=ins["depth"] + 0.5,
                   base=[sx, sy, head_h - ins["depth"]], operation="cut", targets=["Head"])
    # wire clips on both sides: one M3 pilot each
    from parts import clips
    cy, cz = clips.screw_yz()
    for sx, tag in ((-1, "L"), (1, "R")):
        s.cylinder(f"ClipPilot{tag}", diameter=2.5, height=8.5, base=[sx * (P.head_w / 2 + 0.5), cy, cz],
                   axis=[-sx, 0, 0], operation="cut", targets=["Head"])
    # electronics box on the back (+Y): two M3 pilot holes
    for i, (wx, wz) in enumerate(ebox_screws_world(), 1):
        s.cylinder(f"EboxInsert{i}", diameter=ins["hole"], height=ins["depth"] + 0.5,
                   base=[wx, head_d / 2 + 0.5, wz], axis=[0, -1, 0], operation="cut", targets=["Head"])
    return s


def fit_cartridge_script(name):
    s = build()
    cartridge.build(name, s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, socket_floor_z])
    m = cartridge.board_matrix(name)
    m[11] += socket_floor_z
    s.cmd("file.insert_step", path=str(cartridge.VENDOR / P.BOARDS[name]["step"]), flatten=True,
          name=f"Board_{name}", matrix=m)
    s.cmd("inspect.interference", against=["Head"])
    return s


def led_matrix(side):
    """Local LED frame (z = light direction, origin on the star's front face) to world:
    local z points at the sample (-u), local y stays world Y."""
    ux, _, uz = P.led_axis(side)
    zx, zz = -ux, -uz                 # local z
    xx, xz = -uz, ux                  # local x = Y x z
    ox, _, oz = (ux * P.L_led, 0, uz * P.L_led)
    return [xx, 0, zx, round(ox, 6),
            0, 1, 0, 0.0,
            xz, 0, zz, round(oz, 6)]


def nichia_519a(s, side, tag):
    """Nichia NVSW519A (datasheet STS-DA1-6102D): 3.5 x 3.5 ceramic base 0.77 thick,
    dome 3.1 across, 2.35 tall overall."""
    b = P.LED_519A
    base, dome = f"LedBase{tag}", f"LedDome{tag}"
    s.box(base, body_name=base, length=b["base"], width=b["base"], height=b["base_t"],
          center=[0, 0, b["base_t"] / 2])
    r = b["dome_d"] / 2
    s.cmd("solid.sphere", radius=r, center=[0, 0, b["height"] - r], operation="new",
          name=dome, body_name=dome)
    s._claim("body:" + dome)
    s._claim(dome)
    s.box(f"{dome}Trim", length=4, width=4, height=b["height"] - r, center=[0, 0, (b["height"] - r) / 2],
          operation="cut", targets=[dome])
    s.cmd("solid.move", bodies=[base, dome], matrix=led_matrix(side))


def star_proxy(s, side, tag):
    """A real star: board, emitter dome on its front face, two solder pads and the
    wires that leave them and run back along the bore."""
    axis = list(P.led_axis(side))
    s.cylinder(f"Star{tag}", body_name=f"Star{tag}", diameter=P.star_d, height=P.star_t,
               base=_pt(side, P.L_led), axis=axis)
    nichia_519a(s, side, tag)
    for sy in (-1, 1):
        base = _pt(side, P.L_led - 1.2)
        base[1] = sy * 7.0
        s.cylinder(f"Pad{tag}{sy}", body_name=f"Pad{tag}{sy}", diameter=2.5, height=1.2,
                   base=base, axis=axis)
        wire = _pt(side, P.L_led - 1.2)
        wire[1] = sy * 10.8
        s.cylinder(f"Wire{tag}{sy}", body_name=f"Wire{tag}{sy}", diameter=1.4, height=26.0,
                   base=wire, axis=axis)


def fit_leds_script():
    s = build()
    for side, tag in ((-1, "L"), (1, "R")):
        star_proxy(s, side, tag)
    s.cmd("inspect.interference", against=["Head"])
    return s


def light_path_script():
    """Probe solids that fill the light paths, slightly shrunk: the sensor's view
    envelope (sample to sensor) and each LED beam (seat to sample). Any solid in
    a path, such as a cut that missed, shows as an interference."""
    s = build()
    cartridge.build("opt4048", s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, socket_floor_z])
    s.cone_axis("ViewProbeLow", [0, 0, 0.01], [0, 0, 1], 3.92, 2.35, P.z_stop - 0.01, "new",
                body_name="ViewProbeLow")
    s.cone_axis("ViewProbeHigh", [0, 0, P.z_stop], [0, 0, 1], 2.35, 0.71, P.H_sensor - P.z_stop - 0.05,
                "new", body_name="ViewProbeHigh")
    for side, tag in ((-1, "L"), (1, "R")):
        s.cone_axis(f"BeamProbe{tag}", _pt(side, 0.5), list(P.led_axis(side)), P.beam_r(0.5) - 0.3,
                    P.r_beam_led - 0.3, P.L_led - 2.5, "new", body_name=f"BeamProbe{tag}")
    s.cmd("inspect.interference", against=["Head", "Cartridge"])
    return s


def fit_ebox_script():
    """Head with the electronics box (and its QT Py) on its back, and M3 screw stand-ins."""
    from parts import ebox
    s = build()
    ebox.build("E", s)
    m = ebox_matrix()
    s.cmd("solid.move", bodies=["EBox", "EBoxLid"], matrix=m)
    s.cmd("file.insert_step", path=str(ebox.VENDOR / "qtpy-rp2040.step"), flatten=True,
          name="E QT Py", matrix=_compose(m, ebox.qtpy_matrix()))
    s.cmd("inspect.interference", against=["Head"])
    return s


def _compose(a, b):
    out = []
    for r in range(3):
        for c in range(4):
            v = sum(a[r * 4 + k] * b[k * 4 + c] for k in range(3))
            if c == 3:
                v += a[r * 4 + 3]
            out.append(round(v, 6))
    return out


def fit_clips_script():
    from parts import clips
    s = build()
    clips.build(s)
    s.cmd("inspect.interference", against=["Head"])
    return s
