"""Backing inserts (print one black, one white) and the corner key peg.
Bodies: BackingBlack, BackingWhite, KeyPeg. Laid out side by side."""
import params as P
import scb


def backing(s, name, body, x0):
    w, d = P.tile[0], P.tile[1]
    s.box(name, body_name=body, length=w, width=d, height=P.backing_t,
          center=[x0, 0, P.backing_t / 2])
    # both front corners cut, so the key peg passes in the 0 and 90 degree positions
    for sx, tag in ((-1, "L"), (1, "R")):
        s.cmd("solid.chamfer", edges=[[x0 + sx * w / 2, -d / 2, P.backing_t / 2]],
              distance=P.tile_cut, body=body, name=f"{name}Cut{tag}")


def build(s=None):
    s = s or scb.Script()
    backing(s, "Backing1", "BackingBlack", 0.0)
    backing(s, "Backing2", "BackingWhite", 30.0)
    s.cylinder("KeyPegBody", body_name="KeyPeg", diameter=P.key_peg_d, height=key_peg_len(),
               base=[55.0, 0, 0])
    return s


def key_peg_len():
    # from the hole bottom (3 mm under the pocket floor) to 0.3 mm under the frame top
    return 3.0 + P.tile_pocket_depth() - 0.3
