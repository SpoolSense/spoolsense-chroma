"""Wire clips: one on each side of the head, each held by one M3 screw. The wires
from the LED bore run under the clip's groove, back to the electronics box.
Bodies: ClipL, ClipR (placed on the head)."""
import scb
from parts import head

L_Y, W_Z, T_X = 10.0, 12.0, 4.0     # clip size: along Y, along Z, out of the face
GROOVE_W, GROOVE_D = 3.5, 2.5
CENTRE = (12.5, 25.0)               # (y, z) on the side face
SCREW_DZ, GROOVE_DZ = -3.0, 3.0


def screw_yz():
    return (CENTRE[0], CENTRE[1] + SCREW_DZ)


def build(s=None):
    s = s or scb.Script()
    hx = head.head_size()[0] / 2
    cy, cz = CENTRE
    for sx, tag in ((-1, "L"), (1, "R")):
        body = f"Clip{tag}"
        s.box(f"{body}Block", body_name=body, length=T_X, width=L_Y, height=W_Z,
              center=[sx * (hx + T_X / 2), cy, cz])
        s.box(f"{body}Groove", length=GROOVE_D * 2, width=L_Y + 2, height=GROOVE_W,
              center=[sx * hx, cy, cz + GROOVE_DZ], operation="cut", targets=[body])
        s.cylinder(f"{body}Hole", diameter=3.4, height=T_X + 2, base=[sx * (hx - 1), cy, cz + SCREW_DZ],
                   axis=[sx, 0, 0], operation="cut", targets=[body])
    return s
