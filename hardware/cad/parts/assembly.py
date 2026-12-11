"""Everything in place on the tile frame: head resting on the tile, OPT4048
cartridge (with its board) in the socket, LED stars in their seats, shuttle
round the head, peg in station T's hole."""
import params as P
import scb
from parts import cartridge, clips, ebox, frame_tiles, head, shuttle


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
    clips.build(s)
    s.cmd("solid.move", bodies=["ClipL", "ClipR"], translate=[0, 0, lift])
    ebox.build("E", s)
    mb = list(head.ebox_matrix())
    mb[11] += lift
    drv = ebox.driver_standin("E", s)
    s.cmd("solid.move", bodies=["EBox", "EBoxLid"] + drv, matrix=mb)
    if board:
        s.cmd("file.insert_step", path=str(ebox.VENDOR / "qtpy-rp2040.step"), flatten=True,
              name="QtPy_assembly", matrix=head._compose(mb, ebox.qtpy_matrix()))
        m = cartridge.board_matrix("opt4048")
        m[11] += head.socket_floor_z + lift
        s.cmd("file.insert_step", path=str(cartridge.VENDOR / P.BOARDS["opt4048"]["step"]),
              flatten=True, name="Board_assembly", matrix=m)
    return s


def fit_script():
    import hardware
    s = build()
    hardware.add_to(s)
    s.cmd("inspect.interference", skip_within="occurrence")
    return s
