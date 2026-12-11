"""Every screw in the scanner: where it goes (assembly coordinates, head resting on
the tile) and the shopping list. Screws are drawn with their shank at the thread
root (the pilot-hole size), so they show in the assembly without overlapping."""
from collections import Counter

import params as P
from parts import cartridge, clips, ebox, head

SPEC = {  # size: (head diameter, head height, thread root = pilot, nominal)
    "M3": (5.5, 2.4, 2.5, 3.0),
    "M2.5": (4.5, 2.0, 2.1, 2.5),
    "M2": (3.8, 1.6, 1.6, 2.0),
}


def _name(size, length, kind):
    if kind == "machine":
        return f"{size} x {length:g} pan head machine screw"
    return f"{size} x {length:g} pan head, self-tapping for plastic"


def _apply(m, p, d=False):
    x, y, z = p
    if d:
        return [m[r * 4] * x + m[r * 4 + 1] * y + m[r * 4 + 2] * z for r in range(3)]
    return [m[r * 4] * x + m[r * 4 + 1] * y + m[r * 4 + 2] * z + m[r * 4 + 3] for r in range(3)]


def screws(lift=P.tile_proud, board="opt4048"):
    """List of (label, size, length, head_point, direction_into_material, kind, insert_at).
    kind is "machine" (into a heat-set insert) or "tap" (self-tapping into a pilot)."""
    out = []
    zc = head.socket_floor_z + lift
    b = P.BOARDS[board]
    pcb_back = P.h_face + b["protrusion"] + b["pcb_t"]
    size, length = ("M2.5", 6) if board == "opt4048" else ("M3", 6)
    for i, (x, y) in enumerate(b["holes"], 1):
        out.append((f"BoardScrew{i}", size, length, [x, y, zc + pcb_back], [0, 0, -1], "tap", None))
    for i, (x, y) in enumerate(P.cap_screws, 1):
        out.append((f"CapScrew{i}", "M3", 6, [x, y, zc + P.cart_h + P.cap_t], [0, 0, -1], "machine",
                    [x, y, head.head_h + lift]))
    mb = list(head.ebox_matrix())
    mb[11] += lift
    down = _apply(mb, (0, 0, -1), d=True)
    for i, (x, y) in enumerate(ebox.SCREWS, 1):
        out.append((f"EboxScrew{i}", "M3", 8, _apply(mb, (x, y, ebox.FLOOR)), down, "machine",
                    _apply(mb, (x, y, 0.0))))
    for i, (x, y) in enumerate(ebox.LID_SCREWS, 1):
        out.append((f"LidScrew{i}", "M2.5", 8, _apply(mb, (x, y, ebox.OUTER[2] + ebox.LID_T)), down, "machine",
                    _apply(mb, (x, y, ebox.OUTER[2] - 1.85))))
    for i, (x, y) in enumerate(ebox.drv_posts(), 1):
        top = ebox.FLOOR + ebox.DRV["post_h"] + ebox.DRV["t"]
        out.append((f"DrvScrew{i}", "M2", 5, _apply(mb, (x, y, top)), down, "tap", None))
    cy, cz = clips.screw_yz()
    hx = P.head_w / 2 + clips.T_X
    for sx, tag in ((-1, "L"), (1, "R")):
        out.append((f"ClipScrew{tag}", "M3", 10, [sx * hx, cy, cz + lift], [-sx, 0, 0], "tap", None))
    return out


def add_to(s):
    """Draw every screw as a body (steel grey)."""
    names, inserts = [], []
    for label, size, length, p, d, kind, ins_at in screws():
        hd, hh, root, nominal = SPEC[size]
        shank = nominal if kind == "machine" else root
        s.cylinder(f"{label}Head", body_name=label, diameter=hd, height=hh,
                   base=[round(p[k] - d[k] * hh, 4) for k in range(3)], axis=list(d))
        s.cylinder(f"{label}Shank", diameter=shank, height=length, base=[round(v, 4) for v in p],
                   axis=list(d), operation="join", targets=[label])
        names.append(label)
        if ins_at is not None:
            ins = P.INSERTS[size]
            body = f"{label}Insert"
            s.cylinder(f"{body}Outer", body_name=body, diameter=ins["hole"], height=ins["length"],
                       base=[round(v, 4) for v in ins_at], axis=list(d))
            s.cylinder(f"{body}Bore", diameter=nominal, height=ins["length"] + 2,
                       base=[round(ins_at[k] - d[k], 4) for k in range(3)], axis=list(d),
                       operation="cut", targets=[body])
            inserts.append(body)
    s.cmd("appearance.assign", bodies=names, color="#9aa0a6")
    if inserts:
        s.cmd("appearance.assign", bodies=inserts, color="#c9a227")
    return names + inserts


def bom():
    items = screws()
    c = Counter(_name(size, length, kind) for _, size, length, _, _, kind, _ in items)
    c.update(f"{size} heat-set insert" for _, size, _, _, _, _, ins in items if ins is not None)
    # the second cartridge (AS7343) has its own four board screws
    c[_name("M3", 6, "tap")] += 4
    return dict(c)
