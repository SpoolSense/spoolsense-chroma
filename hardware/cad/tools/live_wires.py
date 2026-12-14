#!/usr/bin/env python3
"""Draw the wire routes in the open 'Scanner v2' design (visual only)."""
import base64
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import params as P  # noqa: E402
import scb  # noqa: E402
import sc  # noqa: E402
from parts import clips, ebox, head  # noqa: E402

LIFT = P.tile_proud
# x in the box between the driver board's end and the box's right wall: the
# cables rise here, above the board, before they cross the box
GAP_X = (ebox.drv_x0() + ebox.DRV["w"] + ebox.OUTER[0] / 2 - ebox.WALL) / 2
C = P.C45


def axis_pt(side, s_, y):
    ux, _, uz = P.led_axis(side)
    return [ux * s_, y, uz * s_ + LIFT]


def box_pt(bx, by, bz):
    m = head.ebox_matrix()
    m[11] += LIFT
    return [m[r * 4] * bx + m[r * 4 + 1] * by + m[r * 4 + 2] * bz + m[r * 4 + 3] for r in range(3)]


def wire(s, name, pts, d, color):
    """One body per straight piece, plus a ball at each bend (no booleans)."""
    clean = [pts[0]]
    for q in pts[1:]:
        if math.dist(q, clean[-1]) > 0.05:
            clean.append(q)
    pts = clean
    bodies = []
    for i in range(len(pts)):
        if i > 0:
            p, q = pts[i - 1], pts[i]
            v = [q[k] - p[k] for k in range(3)]
            n = math.sqrt(sum(x * x for x in v))
            body = f"{name}_{i:02d}"
            s.cmd("solid.cylinder", diameter=d, height=round(n, 3), base=[round(x, 3) for x in p],
                  axis=[round(x / n, 5) for x in v], operation="new", body_name=body, name=body)
            bodies.append(body)
        if 0 < i < len(pts) - 1:
            body = f"{name}_bend{i:02d}"
            s.cmd("solid.sphere", radius=d / 2, center=[round(x, 3) for x in pts[i]], operation="new",
                  body_name=body, name=body)
            bodies.append(body)
    s.cmd("appearance.assign", bodies=bodies, color=color)


def led_route(side):
    hx = P.head_w / 2
    cy, cz = clips.CENTRE
    gz = cz + clips.GROOVE_DZ + LIFT
    exit_s = hx / C                                   # the groove leaves the side face here
    pts = [axis_pt(side, P.L_led - 1.0, 7.0),         # solder pad on the star's front face
           axis_pt(side, P.L_led - 1.0, P.groove_r),  # into the groove
           axis_pt(side, exit_s, P.groove_r),         # out of the head's side
           [side * (hx + 1.2), cy - 4, gz + 3],
           [side * (hx + 1.2), cy + 4.5, gz],         # under the clip
           [side * (hx + 3.0), head.head_d / 2 + 2, gz - 3]]
    if side < 0:   # left: small wire hole in the box's left end, over the QT Py
        wx, wy, wz = ebox.WIRE_HOLE_L_AT
        pts += [[side * (hx + 3.0)] + box_pt(wx - 4, wy, wz)[1:], box_pt(wx - 4, wy, wz),
                box_pt(-20, wy, wz), box_pt(ebox.drv_x0() + 2, 6, 12), box_pt(ebox.drv_x0() + 4, 6, 8.5)]
    else:          # right: cable exit in the box's right end
        ex = ebox.OUTER[0] / 2
        pts += [[side * (hx + 3.0)] + box_pt(ex + 4, -2, 5)[1:], box_pt(ex + 4, -2, 5),
                box_pt(GAP_X, -2, 5), box_pt(GAP_X, -2, 11), box_pt(ebox.drv_x0() + 28, -6, 11), box_pt(ebox.drv_x0() + 26, -6, 8.5)]
    return pts


def sensor_route():
    zc = head.socket_floor_z + LIFT
    ex = ebox.OUTER[0] / 2
    hx = P.head_w / 2
    return [[11.5, 0, zc + 4.2],                  # sensor board's right-hand plug
            [17.5, 0, zc + 4.2],                  # out through the cartridge and head slots
            [18.5, 0, head.head_h + LIFT + 3.0],  # up out of the top slot
            [26.0, 8, head.head_h + LIFT + 4.0],
            [hx + 4, head.head_d / 2 + 6, head.head_h + LIFT - 6],
            [hx + 4] + box_pt(ex + 4, 2, 5)[1:], box_pt(ex + 4, 2, 5),
            box_pt(GAP_X, 2, 5), box_pt(GAP_X, 2, 14), box_pt(-4, 2, 14), box_pt(-11.0, -1.9, 9.5)]   # QT Py STEMMA QT plug


def main():
    s = scb.Script()
    s.cmd("solid.remove", bodies=["WireL-1", "WireL1", "WireR-1", "WireR1"])
    wire(s, "LedWiresL", led_route(-1), 2.2, "#c0392b")
    wire(s, "LedWiresR", led_route(1), 2.2, "#c0392b")
    wire(s, "SensorCable", sensor_route(), 2.0, "#1f6fe5")
    c = sc.Client(headless=False)
    try:
        r = c.call("batch", {"commands": s.commands, "verbose": False})
        if r.get("isError"):
            print("FAIL " + r["content"][0]["text"][:900])
            return 1
        print("ok   wires drawn")
        for name, cam in (("live_wires_right", {"target": [10, 15, 30], "yaw": 0.9, "pitch": 0.35, "distance": 160}),
                          ("live_wires_left", {"target": [-10, 15, 30], "yaw": -0.9, "pitch": 0.35, "distance": 160})):
            r = c.call("screenshot", {"source": "model", "width": 1000, "height": 700, "camera": cam})
            for x in r.get("content", []):
                if x.get("type") == "image":
                    (HERE.parent / "out" / f"{name}.png").write_bytes(base64.b64decode(x["data"]))
                    print("picture", name)
    finally:
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
