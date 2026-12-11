#!/usr/bin/env python3
"""Full scanner in a new SolidCraft tab: frame, tile, shuttle, head with the OPT4048
cartridge, Nichia 519A LEDs, and the electronics box on the back of the head."""
import base64
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import params as P  # noqa: E402
import scb  # noqa: E402
import sc  # noqa: E402
from parts import cartridge, clips, ebox, frame_tiles, head, led_cap, shuttle  # noqa: E402
import hardware  # noqa: E402

LIFT = P.tile_proud


def lifted(m):
    m = list(m)
    m[11] += LIFT
    return m


def stages():
    out = []
    s = frame_tiles.fit_script_body(scb.Script())
    s.cmd("appearance.assign", bodies=["Tile"], color="#16a085")
    s.cmd("appearance.assign", bodies=["SeatBacking"], color="#202020")
    s.cmd("appearance.assign", bodies=["FrameTiles"], color="#555555")
    out.append(("Tile frame with a tile", s.commands))

    s = scb.Script()
    head.build(s)
    s.cmd("solid.move", bodies=["Head"], translate=[0, 0, LIFT])
    out.append(("Head", s.commands))

    s = scb.Script()
    cartridge.build("opt4048", s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, head.socket_floor_z + LIFT])
    m = cartridge.board_matrix("opt4048")
    m[11] += head.socket_floor_z + LIFT
    s.cmd("file.insert_step", path=str(cartridge.VENDOR / P.BOARDS["opt4048"]["step"]), flatten=True,
          name="OPT4048 board", matrix=m)
    s.cmd("appearance.assign", bodies=["Cartridge", "Cap"], color="#2f6fb4")
    out.append(("Sensor cartridge with the OPT4048 board", s.commands))

    s = scb.Script()
    for side, tag in ((-1, "L"), (1, "R")):
        head.star_proxy(s, side, tag)
    names = [c["params"]["body_name"] for c in s.commands if c["params"].get("body_name")]
    s.cmd("solid.move", bodies=names, translate=[0, 0, LIFT])
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith("Star")], color="#b87333")
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith("LedBase")], color="#f0f0f0")
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith("LedDome")], color="#f2c94c")
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith(("Pad", "Wire"))], color="#c0392b")
    out.append(("Nichia 519A LEDs on copper stars", s.commands))

    s = scb.Script()
    led_cap.build(s)
    for side in (-1, 1):
        ux, _, uz = P.led_axis(side)
        t = P.L_led + P.star_t
        s.cmd("solid.move", bodies=["LedRetainer"], copy=True,
              matrix=[uz, 0, ux, round(ux * t, 6), 0, 1, 0, 0.0, -ux, 0, uz, round(uz * t + LIFT, 6)])
    s.cmd("solid.remove", bodies=["LedRetainer"])
    s.cmd("appearance.assign", bodies=["LedRetainer (2)", "LedRetainer (3)"], color="#333333")
    out.append(("LED retainers pushed in behind the stars", s.commands))

    s = scb.Script()
    ebox.build("E", s)
    mb = lifted(head.ebox_matrix())
    drv = ebox.driver_standin("E", s)
    s.cmd("solid.move", bodies=["EBox", "EBoxLid"] + drv, matrix=mb)
    s.cmd("file.insert_step", path=str(ebox.VENDOR / "qtpy-rp2040.step"), flatten=True,
          name="QT Py RP2040", matrix=head._compose(mb, ebox.qtpy_matrix()))
    s.cmd("appearance.assign", bodies=["EBox", "EBoxLid"], color="#8e44ad")
    s.cmd("appearance.assign", bodies=["EDrvBoard"], color="#2e8b57")
    out.append(("Electronics box with the QT Py, on the back of the head", s.commands))

    s = scb.Script()
    clips.build(s)
    s.cmd("solid.move", bodies=["ClipL", "ClipR"], translate=[0, 0, LIFT])
    s.cmd("appearance.assign", bodies=["ClipL", "ClipR"], color="#444444")
    out.append(("Wire clips on both sides", s.commands))

    s = scb.Script()
    hardware.add_to(s)
    out.append(("All the screws", s.commands))

    s = scb.Script()
    shuttle.build(s)
    s.cmd("appearance.assign", bodies=["Shuttle"], color="#e67e22")
    s.cmd("browser.opacity", percent=25, bodies=["Head"])
    s.cmd("browser.opacity", percent=30, bodies=["Cartridge", "Cap", "EBox", "EBoxLid"])
    out.append(("Shuttle; head and boxes made see-through", s.commands))
    return out


def main():
    c = sc.Client(headless=False)
    try:
        replace = "--replace" in sys.argv
        r = c.call("call_command", {"id": "file.new", "params": {"name": "Scanner v2 (519A, box on head)",
                                                                 "new_tab": not replace}})
        print(("ok   " if not r.get("isError") else "FAIL ") + "new tab")
        for label, cmds in stages():
            r = c.call("batch", {"commands": cmds, "verbose": False})
            print(("ok   " if not r.get("isError") else "FAIL ") + label)
            if r.get("isError"):
                print(r["content"][0]["text"][:900])
                return 1
            time.sleep(2.5)
        r = c.call("screenshot", {"source": "model", "width": 1100, "height": 750,
                                  "camera": {"target": [0, 10, 22], "yaw": 2.5, "pitch": 0.45, "distance": 210}})
        for x in r.get("content", []):
            if x.get("type") == "image":
                (HERE.parent / "out" / "live_full.png").write_bytes(base64.b64decode(x["data"]))
                print("picture saved")
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
