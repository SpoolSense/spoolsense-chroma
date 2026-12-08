#!/usr/bin/env python3
"""Build a part live in the open SolidCraft app, in stages, with a pause between.

  python3 hardware/cad/tools/live.py head [pause_seconds]
"""
import base64
import importlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import sc  # noqa: E402

# stage label -> feature-name prefixes that belong to it (in build order)
STAGES = {
    "head": [
        ("Block", ["Block"]),
        ("View path and stop", ["ViewVoid", "Stop"]),
        ("Baffle tube and rings", ["Tube", "Ring"]),
        ("LED beams, seats and wire grooves", ["Beam", "LedBore", "StarRelief", "WireGroove"]),
        ("Cartridge socket and key", ["Socket", "KeySketch", "SocketKey"]),
        ("Cable slot", ["HeadCableSlot"]),
    ],
}


def inside_stages():
    """Components in and around the head already built in the app (live 'head')."""
    import params as P
    import scb
    from parts import cartridge, frame_tiles, head, shuttle
    lift = P.tile_proud
    out = []

    s = scb.Script()
    s.cmd("solid.move", bodies=["Head"], translate=[0, 0, lift])
    cartridge.build("opt4048", s)
    s.cmd("solid.move", bodies=["Cartridge", "Cap"], translate=[0, 0, head.socket_floor_z + lift])
    s.cmd("appearance.assign", bodies=["Cartridge", "Cap"], color="#2f6fb4")
    out.append(("Sensor cartridge in the socket", s.commands))

    s = scb.Script()
    m = cartridge.board_matrix("opt4048")
    m[11] += head.socket_floor_z + lift
    s.cmd("file.insert_step", path=str(cartridge.VENDOR / P.BOARDS["opt4048"]["step"]),
          flatten=True, name="OPT4048 board", matrix=m)
    out.append(("OPT4048 sensor board (real 3D model)", s.commands))

    s = scb.Script()
    names = []
    for side, tag in ((-1, "L"), (1, "R")):
        head.star_proxy(s, side, tag)
    for c in s.commands:
        if c["params"].get("body_name"):
            names.append(c["params"]["body_name"])
    s.cmd("solid.move", bodies=names, translate=[0, 0, lift])
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith("Star")], color="#e8e8e8")
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith("Emitter")], color="#f2c94c")
    s.cmd("appearance.assign", bodies=[n for n in names if n.startswith(("Pad", "Wire"))], color="#c0392b")
    out.append(("LED boards with emitters, pads and wires", s.commands))

    s = scb.Script()
    s.cmd("browser.opacity", percent=25, bodies=["Head"])
    s.cmd("browser.opacity", percent=35, bodies=["Cap"])
    out.append(("Head made see-through", s.commands))

    s = scb.Script()
    shuttle.build(s)
    s.cmd("appearance.assign", bodies=["Shuttle"], color="#e67e22")
    out.append(("Shuttle round the head", s.commands))

    s = frame_tiles.fit_script_body(scb.Script())
    s.cmd("appearance.assign", bodies=["Tile"], color="#16a085")
    s.cmd("appearance.assign", bodies=["SeatBacking"], color="#202020")
    s.cmd("appearance.assign", bodies=["FrameTiles"], color="#555555")
    out.append(("Tile frame with backing, tile and key peg", s.commands))
    return out


def stage_of(cmd, stages):
    name = cmd["params"].get("name", "")
    for i, (_, prefixes) in enumerate(stages):
        if any(name.startswith(p) for p in prefixes):
            return i
    return None


def main(part, pause):
    if part == "inside":
        plan = inside_stages()
    else:
        mod = importlib.import_module(f"parts.{part}")
        cmds = mod.build().commands
        stages = STAGES[part]
        groups = [[] for _ in stages]
        current = 0
        for c in cmds:
            i = stage_of(c, stages)
            if i is not None:
                current = i
            groups[current].append(c)  # unnamed steps (sketch lines) stay with the stage before
        plan = [(label, g) for (label, _), g in zip(stages, groups)]
    client = sc.Client(headless=False)
    try:
        r = client.call("inspect_design", {"measure": False, "sketches": False})
        state = json.loads(r["content"][0]["text"])
        bodies = {b if isinstance(b, str) else b.get("name") for b in state.get("bodies", [])}
        if part == "inside":
            if bodies != {"Head"}:
                print(f"Expected only the head in the open design, found {sorted(bodies)}; stopping.")
                return 1
        elif state.get("dirty") or state.get("timeline"):
            print("The open design is not empty; stopping so nothing is lost.")
            return 1
        for label, group in plan:
            r = client.call("batch", {"commands": group, "verbose": False})
            ok = not r.get("isError")
            print(("ok   " if ok else "FAIL ") + label)
            if not ok:
                print(r["content"][0]["text"][:800])
                return 1
            time.sleep(pause)
        r = client.call("screenshot", {"source": "model", "view": "iso", "width": 900, "height": 650})
        for c in r.get("content", []):
            if c.get("type") == "image":
                out = HERE.parent / "out" / f"live_{part}.png"
                out.write_bytes(base64.b64decode(c["data"]))
                print(f"picture: {out}")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 3.0))
