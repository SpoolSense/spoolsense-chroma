"""Everything in place on the tile frame: head resting on the tile, OPT4048
cartridge (with its board) in the socket, LED stars in their seats, shuttle
round the head, peg in station T's hole."""
import params as P
import scb
from parts import cartridge, frame_tiles, head, shuttle


def build(s=None, board=True):
    s = frame_tiles.fit_script_body(s or scb.Script())
    lift = P.tile_proud  # the head rests on the tile, which stands proud of the frame
    head.build(s)
    cartridge.build("opt4048", s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, head.socket_floor_z])
    for side, tag in ((-1, "L"), (1, "R")):
        s.cylinder(f"Star{tag}", body_name=f"Star{tag}", diameter=P.star_d, height=P.star_t,
                   base=head._pt(side, P.L_led), axis=list(P.led_axis(side)))
    s.cmd("solid.move", bodies=["Head", "Cartridge", "Cap", "StarL", "StarR"], translate=[0, 0, lift])
    shuttle.build(s)
    if board:
        m = cartridge.board_matrix("opt4048")
        m[11] += head.socket_floor_z + lift
        s.cmd("file.insert_step", path=str(cartridge.VENDOR / P.BOARDS["opt4048"]["step"]),
              flatten=True, name="Board_assembly", matrix=m)
    return s


def fit_script():
    s = build()
    s.cmd("inspect.interference")
    return s
