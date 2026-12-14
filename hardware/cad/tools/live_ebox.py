#!/usr/bin/env python3
"""Show both electronics-box options side by side in the open SolidCraft app."""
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
from parts import cartridge, ebox, head  # noqa: E402

X1, X2 = -70.0, 80.0          # the two heads
BOX1 = (X1 - P.head_w / 2 - 15 - ebox.OUTER[0] / 2, 0.0, 0.0)
BOX2_T = (X2, head.head_d / 2, head.head_h / 2)


def compose(a, b):
    """a after b, both 3x4 row-major."""
    out = []
    for r in range(3):
        for c in range(4):
            v = sum(a[r * 4 + k] * b[k * 4 + c] for k in range(3))
            if c == 3:
                v += a[r * 4 + 3]
            out.append(round(v, 6))
    return out


M1 = [1, 0, 0, BOX1[0], 0, 1, 0, BOX1[1], 0, 0, 1, BOX1[2]]
# -90 deg about X: (x, y, z) -> (x, z, -y): the box floor faces the head's back (-Y)
M2 = [1, 0, 0, BOX2_T[0], 0, 0, 1, BOX2_T[1], 0, -1, 0, BOX2_T[2]]


def box_stage(p, m, label):
    s = scb.Script()
    ebox.build(p, s)
    bodies = [f"{p}Box", f"{p}BoxLid"]
    # stand-in driver parts
    ebox.contents.__wrapped__ if hasattr(ebox.contents, "__wrapped__") else None
    x_in = -ebox.INNER[0] / 2
    dx0 = x_in + ebox.QTPY["l"] + 6.0
    z0 = ebox.FLOOR + ebox.DRV["post_h"]
    s.box(f"{p}DrvBoard", body_name=f"{p}DrvBoard", length=ebox.DRV["w"], width=ebox.DRV["d"],
          height=ebox.DRV["t"], center=[dx0 + ebox.DRV["w"] / 2, 0, z0 + ebox.DRV["t"] / 2])
    parts = [f"{p}DrvBoard"]
    for i, (cx, cy) in enumerate(((dx0 + 9, -4), (dx0 + 21, -4)), 1):
        s.cylinder(f"{p}Transistor{i}", body_name=f"{p}Transistor{i}", diameter=4.6, height=5.0,
                   base=[cx, cy, z0 + ebox.DRV["t"]])
        parts.append(f"{p}Transistor{i}")
    s.cmd("solid.move", bodies=bodies + parts, matrix=m)
    s.cmd("file.insert_step", path=str(ebox.VENDOR / "qtpy-rp2040.step"), flatten=True,
          name=f"{p} QT Py RP2040", matrix=compose(m, ebox.qtpy_matrix()))
    s.cmd("appearance.assign", bodies=bodies, color="#8e44ad")
    s.cmd("appearance.assign", bodies=[f"{p}DrvBoard"], color="#2e8b57")
    s.cmd("appearance.assign", bodies=[b for b in parts if "Transistor" in b], color="#222222")
    s.cmd("browser.opacity", percent=35, bodies=bodies)
    return (label, s.commands)


def stages():
    out = []
    s = scb.Script()
    head.build(s)
    cartridge.build("opt4048", s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, head.socket_floor_z])
    s.cmd("solid.move", bodies=["Head", "Cartridge", "Cap"], translate=[X1, 0, 0])
    s.cmd("solid.move", bodies=["Head", "Cartridge", "Cap"], translate=[X2 - X1, 0, 0], copy=True)
    out.append(("Two heads with their sensor cartridges", s.commands))
    out.append(box_stage("T", M1, "Option 1: box on the table, beside the head"))
    out.append(box_stage("H", M2, "Option 2: box on the back of the head"))
    s = scb.Script()
    for name, text, x in (("Label1", "1  BOX ON THE TABLE", X1 - 95), ("Label2", "2  BOX ON THE HEAD", X2 - 45)):
        s.cmd("sketch.create", plane="XY", name=f"{name}Sketch")
        s.cmd("sketch.text", text=text, at=[x, -45], height=7)
        s.cmd("sketch.finish")
        s.cmd("solid.extrude", distance=1.0, operation="new", name=name, body_name=name)
    s.cmd("appearance.assign", bodies=["Label1", "Label2"], color="#f5f5f5")
    out.append(("Labels", s.commands))
    return out


def main():
    c = sc.Client(headless=False)
    try:
        r = c.call("call_command", {"id": "file.save",
                                    "params": {"path": str(HERE.parent / "build" / "live_assembly.sc")}})
        print(("ok   " if not r.get("isError") else "FAIL ") + "saved the scanner design to build/live_assembly.sc")
        if r.get("isError"):
            print(r["content"][0]["text"][:500])
            return 1
        r = c.call("call_command", {"id": "file.new",
                                    "params": {"name": "Electronics box options", "new_tab": True}})
        print(("ok   " if not r.get("isError") else "FAIL ") + "new tab")
        if r.get("isError"):
            print(r["content"][0]["text"][:500])
            return 1
        for label, cmds in stages():
            r = c.call("batch", {"commands": cmds, "verbose": False})
            print(("ok   " if not r.get("isError") else "FAIL ") + label)
            if r.get("isError"):
                print(r["content"][0]["text"][:900])
                return 1
            time.sleep(2.5)
        s = scb.Script()
        s.cmd("browser.opacity", percent=30, bodies=["Head", "Head (2)"])
        c.call("batch", {"commands": s.commands, "verbose": False})
        r = c.call("screenshot", {"source": "model", "width": 1100, "height": 650,
                                  "camera": {"target": [-20, 0, 15], "yaw": 0.35, "pitch": 0.5, "distance": 330}})
        for x in r.get("content", []):
            if x.get("type") == "image":
                (HERE.parent / "out" / "live_ebox.png").write_bytes(base64.b64decode(x["data"]))
                print("picture saved")
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
