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
        s.cone_axis(f"Beam{tag}", _pt(side, -2.0), axis, r0, P.r_beam_led, P.L_led + 2.0 + 0.5,
                    "cut", targets=["Head"])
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
    slot_lo = socket_floor_z + P.cart_floor
    s.box("HeadCableSlot", length=P.head_w / 2 - socket_w / 2 + 2, width=P.slot_w,
          height=head_h - slot_lo + 1,
          center=[(P.head_w / 2 + socket_w / 2) / 2, 0, slot_lo + (head_h - slot_lo + 1) / 2],
          operation="cut", targets=["Head"])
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


def fit_leds_script():
    s = build()
    for side, tag in ((-1, "L"), (1, "R")):
        s.cylinder(f"Star{tag}", body_name=f"Star{tag}", diameter=P.star_d, height=P.star_t,
                   base=_pt(side, P.L_led), axis=list(P.led_axis(side)))
    s.cmd("inspect.interference", against=["Head"])
    return s
