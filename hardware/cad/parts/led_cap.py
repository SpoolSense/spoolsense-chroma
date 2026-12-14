"""LED retainer: a tube pushed into the LED bore behind the star. Three crush
ribs hold it by friction; the wires leave through its bore. Body: LedRetainer."""
import params as P
import scb


def build(s=None):
    s = s or scb.Script()
    od = P.star_d + 2 * P.fit - 0.2   # slides in with 0.1 per side
    s.cylinder("RetainerTube", body_name="LedRetainer", diameter=od, height=P.retainer_len)
    s.cylinder("RetainerBore", diameter=12.0, height=P.retainer_len + 2, base=[0, 0, -1],
               operation="cut", targets=["LedRetainer"])
    for i, ang in enumerate((90, 210, 330), 1):
        import math
        r = od / 2
        x, y = r * math.cos(math.radians(ang)), r * math.sin(math.radians(ang))
        s.cylinder(f"Rib{i}", diameter=0.8, height=P.retainer_len - 2, base=[round(x, 4), round(y, 4), 2.0],
                   operation="join", targets=["LedRetainer"])
    return s
