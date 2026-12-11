"""Measurement tile, 25 x 25 x 3, lying with its measuring face up (+Z).
Printed standing on its -Y edge, so the measuring face is a sidewall and the
layer lines run along X. Cut corner at (-X, -Y); the ID is engraved on the +Y
edge. Body: Tile."""
import params as P
import scb


def build(tile_id="T000", s=None):
    s = s or scb.Script()
    w, d, t = P.tile
    s.box("TileBlock", body_name="Tile", length=w, width=d, height=t, center=[0, 0, t / 2])
    s.cmd("solid.chamfer", edges=[[-w / 2, -d / 2, t / 2]], distance=P.tile_cut, body="Tile",
          name="TileCut")
    s.cmd("sketch.create", plane={"origin": [0, d / 2, 0], "x_dir": [-1, 0, 0], "y_dir": [0, 0, 1]},
          name="TileIdSketch")
    s.cmd("sketch.text", text=tile_id, at=[-6.0, 0.6], height=1.8)
    s.cmd("sketch.finish")
    s.cmd("solid.extrude", distance=0.4, direction="negative", operation="cut", name="TileId",
          targets=["Tile"])
    s.cmd("body.print_face", body="Tile", point=[0, -d / 2, t / 2])
    return s
