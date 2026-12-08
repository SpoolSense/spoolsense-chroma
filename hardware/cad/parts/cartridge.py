"""Sensor cartridge: holds one sensor board face-down with its sensor face at
(0, 0, h_face). Origin: centre of the floor bottom. Bodies: Cartridge, Cap."""
from pathlib import Path

import params as P
import scb

VENDOR = Path(__file__).resolve().parent.parent / "vendor"


def board_matrix(name):
    """3x4 row-major matrix: vendor STEP board turned face-down (180 deg about X),
    its sensor face moved to (0, 0, h_face)."""
    x, y, z = P.BOARDS[name]["sensor_face_step"]
    return [1, 0, 0, -x,
            0, -1, 0, y,
            0, 0, -1, P.h_face + z]


def build(name, s=None, margin=0.0):
    """margin grows the collar outwards and upwards (for the clearance check)."""
    b = P.BOARDS[name]
    s = s or scb.Script()
    w, h, fl = P.cart_w, P.cart_h, P.cart_floor
    inner = w - 2 * P.wall
    ph = P.post_h(name)
    s.box("Shell", body_name="Cartridge", length=w, width=w, height=h, center=[0, 0, h / 2])
    s.box("Cavity", length=inner, width=inner, height=h - fl + 1,
          center=[0, 0, fl + (h - fl + 1) / 2], operation="cut", targets=["Cartridge"])
    for i, (hx, hy) in enumerate(b["holes"], 1):
        s.cylinder(f"Post{i}", diameter=b["post_od"], height=ph + 0.5, base=[hx, hy, fl - 0.5],
                   operation="join", targets=["Cartridge"])
    collar_top = P.h_face - P.collar_gap + margin
    s.cylinder("Collar", diameter=P.collar_od + 2 * margin, height=collar_top - fl + 0.5, base=[0, 0, fl - 0.5],
               operation="join", targets=["Cartridge"])
    for i, (hx, hy) in enumerate(b["holes"], 1):
        s.cylinder(f"Pilot{i}", diameter=b["pilot_d"], height=ph + fl, base=[hx, hy, 0.6],
                   operation="cut", targets=["Cartridge"])
    s.cylinder("ViewBore", diameter=P.collar_id, height=collar_top + 2, base=[0, 0, -1],
               operation="cut", targets=["Cartridge"])
    slot_top = P.h_face + b["protrusion"] + 0.5
    s.box("CableSlot", length=P.wall + 2, width=P.slot_w, height=slot_top - fl,
          center=[w / 2 - P.wall / 2, 0, fl + (slot_top - fl) / 2], operation="cut",
          targets=["Cartridge"])
    s.cmd("solid.chamfer", edges=[[-w / 2, -w / 2, h / 2]], distance=P.key_chamfer,
          body="Cartridge", name="Key")
    # Cap: plate on top with a lip that fits inside the walls
    cx, cy = P.cap_size
    s.box("CapPlate", body_name="Cap", length=cx, width=cy, height=P.cap_t,
          center=[0, 0, h + P.cap_t / 2])
    lip_out = inner - 2 * 0.1
    s.box("CapLip", length=lip_out, width=lip_out, height=P.lip_d + 0.5,
          center=[0, 0, h - P.lip_d / 2 + 0.25], operation="join", targets=["Cap"])
    lip_in = lip_out - 2 * P.lip_w
    s.box("CapLipBore", length=lip_in, width=lip_in, height=P.lip_d,
          center=[0, 0, h - P.lip_d / 2], operation="cut", targets=["Cap"])
    for i, (sx, sy) in enumerate(P.cap_screws, 1):
        s.cylinder(f"CapScrewHole{i}", diameter=3.4, height=P.cap_t + 2, base=[sx, sy, h - 1],
                   operation="cut", targets=["Cap"])
    # notch over the head's cable slot, so the sensor cable can leave upwards
    s.box("CapCableNotch", length=cx / 2 - (w / 2 - 1.0) + 1, width=P.slot_w + 0.4, height=P.cap_t + 2,
          center=[(w / 2 - 1.0 + cx / 2 + 1) / 2, 0, h + P.cap_t / 2], operation="cut", targets=["Cap"])
    return s


def fit_script(name, margin=0.0):
    s = build(name, margin=margin)
    s.cmd("file.insert_step", path=str(VENDOR / P.BOARDS[name]["step"]), flatten=True,
          name=f"Board_{name}", matrix=board_matrix(name))
    s.cmd("inspect.interference", against=["Cartridge", "Cap"])
    return s
