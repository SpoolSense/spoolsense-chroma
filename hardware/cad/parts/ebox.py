"""Electronics box: QT Py RP2040 (real Adafruit model) and the LED driver board.
One design, two places: on the table beside the frame, or on the back of the head.
Origin: centre of the floor bottom; floor on z = 0. Bodies: <p>Box, <p>BoxLid.
The LED driver board here is a stand-in (perfboard with 2 transistors and resistors)
until the circuit is drawn."""
from pathlib import Path

import scb

VENDOR = Path(__file__).resolve().parent.parent / "vendor"

WALL, FLOOR, LID_T = 2.0, 2.0, 2.0
INNER = (60.0, 24.0, 18.0)          # x, y, z
OUTER = (INNER[0] + 2 * WALL, INNER[1] + 2 * WALL, FLOOR + INNER[2])
LEDGE_H = 3.0                        # QT Py sits on ledges, clear of its underside parts
QTPY = dict(w=17.78, l=20.70, t=1.57, usb_c=(8.89, 17.72), usb_z=(0.57, 4.77), usb_tip_y=21.67)
DRV = dict(w=30.0, d=20.0, t=1.6, post_h=4.0)
LIP_FIT = 0.1
SCREWS = [(-6.3, -4.0), (-6.3, 4.0)]   # M3 to the head, in the gap between QT Py and driver board
LID_SCREWS = [(-6.3, -10.3), (-6.3, 10.3)]   # M2.5 lid screws, bosses merged into the side walls
WIRE_HOLE_L_AT = (-(INNER[0] / 2 + WALL / 2), 8.0, 13.0)   # left LED wires, beside the USB hole


def drv_x0():
    return -INNER[0] / 2 + QTPY["l"] + 6.0


def drv_posts():
    dx0 = drv_x0()
    return [(dx0 + 2.5, -DRV["d"] / 2 + 2.5), (dx0 + DRV["w"] - 2.5, -DRV["d"] / 2 + 2.5),
            (dx0 + 2.5, DRV["d"] / 2 - 2.5), (dx0 + DRV["w"] - 2.5, DRV["d"] / 2 - 2.5)]


def driver_standin(p, s):
    """Stand-in LED driver board: perfboard with 2 transistors and 2 resistors."""
    dx0 = drv_x0()
    z0 = FLOOR + DRV["post_h"]
    s.box(f"{p}DrvBoard", body_name=f"{p}DrvBoard", length=DRV["w"], width=DRV["d"], height=DRV["t"],
          center=[dx0 + DRV["w"] / 2, 0, z0 + DRV["t"] / 2])
    for i, (px, py) in enumerate(drv_posts(), 1):
        s.cylinder(f"{p}DrvBoardHole{i}", diameter=2.2, height=DRV["t"] + 2, base=[px, py, z0 - 1],
                   operation="cut", targets=[f"{p}DrvBoard"])
    names = [f"{p}DrvBoard"]
    for i, (cx, cy) in enumerate(((dx0 + 9, -4), (dx0 + 21, -4)), 1):
        s.cylinder(f"{p}Transistor{i}", body_name=f"{p}Transistor{i}", diameter=4.6, height=5.0,
                   base=[cx, cy, z0 + DRV["t"]])
        names.append(f"{p}Transistor{i}")
    for i, (cx, cy) in enumerate(((dx0 + 9, 5), (dx0 + 21, 5)), 1):
        s.box(f"{p}Resistor{i}", body_name=f"{p}Resistor{i}", length=6.5, width=2.4, height=2.4,
              center=[cx, cy, z0 + DRV["t"] + 1.2])
        names.append(f"{p}Resistor{i}")
    return names


def qtpy_matrix(prefix_shift=(0.0, 0.0, 0.0)):
    """QT Py turned so its USB-C faces -X, flush with the inner -X wall, centred on y = 0."""
    x_in = -INNER[0] / 2
    tx = x_in + QTPY["usb_tip_y"] - 0.3          # USB-C face 0.3 mm inside the wall
    ty = -QTPY["w"] / 2
    tz = FLOOR + LEDGE_H
    # rotate +90 deg about Z: board +Y -> world -X
    return [0, -1, 0, tx + prefix_shift[0],
            1, 0, 0, ty + prefix_shift[1],
            0, 0, 1, tz + prefix_shift[2]]


def build(p, s=None):
    s = s or scb.Script()
    ox, oy, oz = OUTER
    ix, iy, iz = INNER
    box, lid = f"{p}Box", f"{p}BoxLid"
    s.box(f"{p}BoxShell", body_name=box, length=ox, width=oy, height=oz, center=[0, 0, oz / 2])
    s.box(f"{p}BoxCavity", length=ix, width=iy, height=iz + 1, center=[0, 0, FLOOR + (iz + 1) / 2],
          operation="cut", targets=[box])
    # QT Py ledges under the board's long edges (its underside parts sit in the middle)
    x_in = -ix / 2
    for sy, tag in ((-1, "A"), (1, "B")):
        s.box(f"{p}QtLedge{tag}", length=QTPY["l"], width=2.2, height=LEDGE_H + 0.5,
              center=[x_in + QTPY["l"] / 2, sy * (QTPY["w"] / 2 - 1.0), FLOOR + (LEDGE_H - 0.5) / 2],
              operation="join", targets=[box])
        s.box(f"{p}QtRail{tag}", length=QTPY["l"], width=1.6, height=LEDGE_H + QTPY["t"] + 1.5,
              center=[x_in + QTPY["l"] / 2, sy * (QTPY["w"] / 2 + 0.2 + 0.8),
                      FLOOR + (LEDGE_H + QTPY["t"] + 1.5) / 2 - 0.25],
              operation="join", targets=[box])
    # USB-C opening in the -X wall
    uz = FLOOR + LEDGE_H + sum(QTPY["usb_z"]) / 2
    s.box(f"{p}UsbOpening", length=WALL + 2, width=12.0, height=7.0, center=[-ox / 2 + WALL / 2, 0, uz],
          operation="cut", targets=[box])
    # LED driver board posts (M2 self-tapping)
    for i, (px, py) in enumerate(drv_posts(), 1):
        s.cylinder(f"{p}DrvPost{i}", diameter=4.5, height=DRV["post_h"] + 0.5, base=[px, py, FLOOR - 0.5],
                   operation="join", targets=[box])
        s.cylinder(f"{p}DrvPilot{i}", diameter=1.6, height=DRV["post_h"] + 0.5, base=[px, py, FLOOR + 0.5],
                   operation="cut", targets=[box])
    for i, (sx, sy) in enumerate(SCREWS, 1):
        s.cylinder(f"{p}MountHole{i}", diameter=3.4, height=FLOOR + 2, base=[sx, sy, -1],
                   operation="cut", targets=[box])
    # left LED wires: small hole in the -X wall, above the QT Py
    wx, wy, wz = WIRE_HOLE_L_AT
    s.cylinder(f"{p}WireHoleL", diameter=4.5, height=WALL + 2, base=[wx + WALL / 2 + 1, wy, wz],
               axis=[-1, 0, 0], operation="cut", targets=[box])
    # lid screw bosses (M2.5 self-tapping), merged into the side walls
    import params as P
    boss_top = oz - 1.85
    ins = P.INSERTS["M2.5"]
    for i, (bx, by) in enumerate(LID_SCREWS, 1):
        s.cylinder(f"{p}LidBoss{i}", diameter=6.0, height=boss_top - FLOOR + 0.5, base=[bx, by, FLOOR - 0.5],
                   operation="join", targets=[box])
        s.cylinder(f"{p}LidInsert{i}", diameter=ins["hole"], height=ins["depth"] + 0.5,
                   base=[bx, by, boss_top - ins["depth"]], operation="cut", targets=[box])
    # right cable exit (sensor cable + right LED wires) in the +X wall, with zip-tie holes in the floor
    s.box(f"{p}CableExit", length=WALL + 2, width=10.0, height=6.0, center=[ox / 2 - WALL / 2, 0, FLOOR + 3.0],
          operation="cut", targets=[box])
    for sy, tag in ((-1, "A"), (1, "B")):
        s.cylinder(f"{p}TieHole{tag}", diameter=3.0, height=FLOOR + 2, base=[ix / 2 - 5.0, sy * 5.0, -1],
                   operation="cut", targets=[box])
    # lid with a lip, and two ribs that hold the QT Py down
    s.box(f"{p}LidPlate", body_name=lid, length=ox, width=oy, height=LID_T, center=[0, 0, oz + LID_T / 2])
    lx, ly = ix - 2 * LIP_FIT, iy - 2 * LIP_FIT
    s.box(f"{p}LidLip", length=lx, width=ly, height=2.0, center=[0, 0, oz - 1.0 + 0.25],
          operation="join", targets=[lid])
    s.box(f"{p}LidLipBore", length=lx - 2.4, width=ly - 2.4, height=2.0, center=[0, 0, oz - 1.0 - 0.01],
          operation="cut", targets=[lid])
    for i, (bx, by) in enumerate(LID_SCREWS, 1):
        s.cylinder(f"{p}LidScrewHole{i}", diameter=2.8, height=LID_T + 4, base=[bx, by, oz - 2.5],
                   operation="cut", targets=[lid])
    top_of_qt = FLOOR + LEDGE_H + QTPY["t"] + 0.2
    for sy, tag in ((-1, "A"), (1, "B")):
        s.box(f"{p}LidRib{tag}", length=QTPY["l"] - 6, width=1.6, height=oz - top_of_qt,
              center=[x_in + QTPY["l"] / 2 + 3, sy * (QTPY["w"] / 2 - 1.0), (oz + top_of_qt) / 2],
              operation="join", targets=[lid])
    return s


def contents(p, s):
    """QT Py (real model) and the stand-in LED driver board, in box coordinates."""
    s.cmd("file.insert_step", path=str(VENDOR / "qtpy-rp2040.step"), flatten=True, name=f"{p}QtPy",
          matrix=qtpy_matrix())
    driver_standin(p, s)
    return s


def fit_script():
    s = build("E")
    contents("E", s)
    s.cmd("inspect.interference", against=["EBox", "EBoxLid"])
    return s


def fit_wires_script():
    """Wire probes (3 mm rods) through the left wire hole and the right cable exit:
    they must pass through the walls without touching the box."""
    s = build("E")
    ox = OUTER[0]
    for tag, (x0, y, z) in (("L", WIRE_HOLE_L_AT), ("R", (ox / 2 - WALL / 2, 0.0, FLOOR + 3.0))):
        sx = -1 if tag == "L" else 1
        s.cylinder(f"WireProbe{tag}", body_name=f"WireProbe{tag}", diameter=3.0, height=10.0,
                   base=[round(sx * (ox / 2 - WALL - 3.0), 4), y, z], axis=[sx, 0, 0])
    s.cmd("inspect.interference", against=["EBox"])
    return s
