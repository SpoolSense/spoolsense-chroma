"""ColorChecker Classic Mini frame: card pocket (4 rows along Y, 6 columns
along X) and one square peg hole per patch at patch + peg_offset. The frame is
big enough that the whole shuttle rests on it for every patch. Frame top z = 0.
Body: FrameChart."""
import params as P
import scb
from parts import head, shuttle

FLOOR = 1.6


def patch_centres():
    return [((c - (P.chart_cols - 1) / 2) * P.patch_pitch, ((P.chart_rows - 1) / 2 - r) * P.patch_pitch)
            for r in range(P.chart_rows) for c in range(P.chart_cols)]


def peg_holes():
    return [(x + P.peg_offset[0], y + P.peg_offset[1]) for x, y in patch_centres()]


def build(s=None):
    s = s or scb.Script()
    hx, hy, _ = head.head_size()
    sx = hx + 2 * P.fit + 2 * shuttle.SLEEVE_WALL
    sy = hy + 2 * P.fit + 2 * shuttle.SLEEVE_WALL
    pts = patch_centres()
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1 = min(xs) - sx / 2 - 4, max(xs) + sx / 2 + 4
    y0 = min(ys) + P.peg_offset[1] - P.peg / 2 - 6
    y1 = max(max(ys) + sy / 2, P.chart_card[0] / 2, max(ys) + P.peg2_offset[1] + P.peg2_slot / 2) + 6
    card_t = P.chart_card[2]
    thick = max(card_t, P.peg_len + 0.5) + FLOOR
    s.box("ChartPlate", body_name="FrameChart", length=x1 - x0, width=y1 - y0, height=thick,
          center=[(x0 + x1) / 2, (y0 + y1) / 2, -thick / 2])
    cw, cd = P.chart_card[1] + 2 * P.fit, P.chart_card[0] + 2 * P.fit  # long side along X
    s.box("CardPocket", length=cw, width=cd, height=card_t + 1, center=[0, 0, -card_t + (card_t + 1) / 2],
          operation="cut", targets=["FrameChart"])
    s.box("CardNotch", length=12, width=6, height=card_t + 1,
          center=[0, cd / 2 + 2, -card_t + (card_t + 1) / 2], operation="cut", targets=["FrameChart"])
    hole = P.peg + 2 * P.peg_slop
    s.box("ChartPegSlot", length=hole, width=P.peg2_slot, height=P.peg_len + 1,
          center=[pts[0][0] + P.peg2_offset[0], pts[0][1] + P.peg2_offset[1], -(P.peg_len + 0.5) / 2 + 0.25],
          operation="cut", targets=["FrameChart"])
    s.cmd("solid.pattern.rectangular", features=["ChartPegSlot"], dir1=[1, 0, 0], count1=P.chart_cols,
          spacing1=P.patch_pitch, dir2=[0, -1, 0], count2=P.chart_rows, spacing2=P.patch_pitch,
          name="ChartPegSlots")
    s.box("ChartPegHole", length=hole, width=hole, height=P.peg_len + 1,
          center=[pts[0][0] + P.peg_offset[0], pts[0][1] + P.peg_offset[1], -(P.peg_len + 0.5) / 2 + 0.25],
          operation="cut", targets=["FrameChart"])
    s.cmd("solid.pattern.rectangular", features=["ChartPegHole"], dir1=[1, 0, 0], count1=P.chart_cols,
          spacing1=P.patch_pitch, dir2=[0, -1, 0], count2=P.chart_rows, spacing2=P.patch_pitch,
          name="ChartPegHoles")
    return s
