"""Shuttle: a sleeve that guides the head up and down, with an arm that ends in
one square peg. The sleeve and arm sit on the frame top (z = 0). Body: Shuttle."""
import params as P
import scb
from parts import head

SLEEVE_H = 12.0
SLEEVE_WALL = 3.0
ARM_W = 10.0
ARM_T = SLEEVE_H  # full height, so the shuttle prints on its top with the peg up


def build(s=None):
    s = s or scb.Script()
    hx, hy, _ = head.head_size()
    ix, iy = hx + 2 * P.fit, hy + 2 * P.fit
    ox, oy = ix + 2 * SLEEVE_WALL, iy + 2 * SLEEVE_WALL
    s.box("Sleeve", body_name="Shuttle", length=ox, width=oy, height=SLEEVE_H,
          center=[0, 0, SLEEVE_H / 2])
    s.box("SleeveBore", length=ix, width=iy, height=SLEEVE_H + 2, center=[0, 0, SLEEVE_H / 2],
          operation="cut", targets=["Shuttle"])
    px, py = P.peg_offset
    y0, y1 = -oy / 2 + 1.0, py - P.peg / 2 - 2.0
    s.box("Arm", length=ARM_W, width=y0 - y1, height=ARM_T, center=[px, (y0 + y1) / 2, ARM_T / 2],
          operation="join", targets=["Shuttle"])
    s.box("Peg", length=P.peg, width=P.peg, height=P.peg_len + 0.5,
          center=[px, py, -(P.peg_len - 0.5) / 2], operation="join", targets=["Shuttle"])
    s.cmd("solid.chamfer", edges=[[px, py - P.peg / 2, -P.peg_len]], distance=0.5, body="Shuttle",
          name="PegTip")
    # second arm and peg, on the far side: it holds rotation (its hole is a slot along Y)
    qx, qy = P.peg2_offset
    z0, z1 = oy / 2 - 1.0, qy + P.peg / 2 + 2.0
    s.box("Arm2", length=ARM_W, width=z1 - z0, height=ARM_T, center=[qx, (z0 + z1) / 2, ARM_T / 2],
          operation="join", targets=["Shuttle"])
    s.box("Peg2", length=P.peg, width=P.peg, height=P.peg_len + 0.5,
          center=[qx, qy, -(P.peg_len - 0.5) / 2], operation="join", targets=["Shuttle"])
    s.cmd("solid.chamfer", edges=[[qx, qy + P.peg / 2, -P.peg_len]], distance=0.5, body="Shuttle",
          name="Peg2Tip")
    return s


def fit_head_script():
    s = build()
    head.build(s)
    s.cmd("inspect.interference", against=["Shuttle"])
    return s
