"""Tile frame. Station T (origin): tile pocket with backing, key-peg holes for
the 0 and 90 degree positions. Station W (x = +80): white PTFE reference.
One square peg hole per station at station + peg_offset. Frame top z = 0.
Body: FrameTiles."""
import params as P
import scb
from parts import inserts, shuttle, head, tile

STATION_W = 80.0
FLOOR = 1.6


def _extent():
    hx, hy, _ = head.head_size()
    sx = hx + 2 * P.fit + 2 * shuttle.SLEEVE_WALL
    sy = hy + 2 * P.fit + 2 * shuttle.SLEEVE_WALL
    x0, x1 = -sx / 2 - 4, STATION_W + sx / 2 + 4
    y0 = P.peg_offset[1] - P.peg / 2 - 6
    y1 = max(sy / 2, P.peg2_offset[1] + P.peg2_slot / 2) + 6
    return x0, x1, y0, y1


def thickness():
    return max(P.tile_pocket_depth() + P.key_hole_depth, P.peg_len + 0.5) + FLOOR


def key_hole_floor_z():
    return -P.tile_pocket_depth() - P.key_hole_depth


def build(s=None):
    s = s or scb.Script()
    depth = P.tile_pocket_depth()
    thick = thickness()
    x0, x1, y0, y1 = _extent()
    s.box("TilePlate", body_name="FrameTiles", length=x1 - x0, width=y1 - y0, height=thick,
          center=[(x0 + x1) / 2, (y0 + y1) / 2, -thick / 2])
    pw = P.tile[0] + 2 * P.fit
    s.box("TilePocket", length=pw, width=pw, height=depth + 1, center=[0, 0, -depth + (depth + 1) / 2],
          operation="cut", targets=["FrameTiles"])
    for tag, cx in (("0", -pw / 2), ("90", pw / 2)):
        kx, ky = P.key_peg_xy(cx, -pw / 2)
        s.cylinder(f"KeyHole{tag}", diameter=P.key_peg_d + 0.2, height=P.key_hole_depth + 0.5,
                   base=[round(kx, 4), round(ky, 4), key_hole_floor_z()], operation="cut",
                   targets=["FrameTiles"])
    s.box("TileNotch", length=10, width=6, height=depth + 1,
          center=[0, pw / 2 + 2, -depth + (depth + 1) / 2], operation="cut", targets=["FrameTiles"])
    pd, pt = P.ptfe_d + 2 * P.fit, P.ptfe_t - P.tile_proud
    s.cylinder("PtfePocket", diameter=pd, height=pt + 1, base=[STATION_W, 0, -pt],
               operation="cut", targets=["FrameTiles"])
    s.box("PtfeNotch", length=8, width=6, height=pt + 1,
          center=[STATION_W, pd / 2 + 1.5, -pt + (pt + 1) / 2], operation="cut", targets=["FrameTiles"])
    hole = P.peg + 2 * P.peg_slop
    for tag, sx in (("T", 0.0), ("W", STATION_W)):
        s.box(f"PegHole{tag}", length=hole, width=hole, height=P.peg_len + 1,
              center=[sx + P.peg_offset[0], P.peg_offset[1], -(P.peg_len + 0.5) / 2 + 0.25],
              operation="cut", targets=["FrameTiles"])
        s.box(f"PegSlot{tag}", length=hole, width=P.peg2_slot, height=P.peg_len + 1,
              center=[sx + P.peg2_offset[0], P.peg2_offset[1], -(P.peg_len + 0.5) / 2 + 0.25],
              operation="cut", targets=["FrameTiles"])
    return s


def fit_script():
    """Frame with backing, tile and key peg seated at station T, 0 degree position."""
    s = fit_script_body(scb.Script())
    s.cmd("inspect.interference", against=["FrameTiles", "Tile"])
    return s


def fit_script_body(s):
    build(s)
    depth = P.tile_pocket_depth()
    inserts.backing(s, "SeatBacking", "SeatBacking", 0.0)
    s.cmd("solid.move", bodies=["SeatBacking"], translate=[0, 0, -depth])
    tile.build("T001", s)
    s.cmd("solid.move", bodies=["Tile"], translate=[0, 0, -depth + P.backing_t])
    pw = P.tile[0] + 2 * P.fit
    kx, ky = P.key_peg_xy(-pw / 2, -pw / 2)
    s.cylinder("SeatKeyPeg", body_name="SeatKeyPeg", diameter=P.key_peg_d,
               height=inserts.key_peg_len(), base=[round(kx, 4), round(ky, 4), key_hole_floor_z()])
    return s
