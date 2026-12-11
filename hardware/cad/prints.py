"""Print face for every printed body: a point on the flat face it prints on.
check.py marks these faces and exports each part laid on them (3MF)."""
import params as P
from parts import ebox, frame_chart, frame_tiles, head, shuttle  # noqa: F401

_fx0, _fx1, _fy0, _fy1 = frame_tiles._extent()
_tile_thick = frame_tiles.thickness()
_chart_thick = max(P.chart_card[2], P.peg_len + 0.5) + frame_chart.FLOOR

PRINT_FACES = {
    "Cartridge": [0.0, P.cart_w / 2 - 2.0, 0.0],                 # floor bottom
    "Cap": [0.0, 0.0, P.cart_h + P.cap_t],                       # plate top, lip up
    "Head": [P.head_w / 2 - 3.0, 0.0, 0.0],                      # bottom face
    "LedRetainer": [(P.star_d / 2 + 6.0) / 2, 0.0, 0.0],         # tube end
    "Shuttle": [0.0, -(head.head_d / 2 + P.fit + shuttle.SLEEVE_WALL / 2), shuttle.SLEEVE_H],  # top, peg up
    "FrameTiles": [_fx0 + 3.0, _fy0 + 3.0, -_tile_thick],        # bottom
    "FrameChart": [0.0, 0.0, -_chart_thick],                     # bottom
    "BackingBlack": [0.0, 0.0, 0.0],
    "BackingWhite": [30.0, 0.0, 0.0],
    "KeyPeg": [55.0, 0.0, 0.0],
    "EBox": [0.0, 12.0, 0.0],                                     # floor
    "EBoxLid": [0.0, 12.0, 22.0],                                 # plate top, lip up
    "ClipL": [-(P.head_w / 2 + 4.0), 12.5, 25.0],              # outer face, groove up
    "ClipR": [P.head_w / 2 + 4.0, 12.5, 25.0],
    "Tile": [0.0, -P.tile[1] / 2, P.tile[2] / 2],                # -Y edge: layers along X
}
