#!/usr/bin/env python3
"""Build every fixture part headless and check it.

  python3 hardware/cad/check.py            all parts and fit checks
  python3 hardware/cad/check.py head ...   only the named entries

A part passes when its script builds with no feature warning, every body is
closed, and the bounding box matches. A fit check passes when
inspect.interference against the real vendor STEP boards finds nothing.
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import params  # noqa: E402
import prints  # noqa: E402

CLI = "/Applications/SolidCraft.app/Contents/MacOS/solidcraft-cli"
BUILD = HERE / "build"
OUT = HERE / "out"
TOL = 0.2
SKIN_LAYERS = ("soldermask", "silkscreen", "paste")

from parts import assembly, cartridge, clips, ebox, frame_chart, frame_tiles, head, inserts, led_cap, shuttle, tile  # noqa: E402

# name: (generator returning scb.Script, expected bbox size or None, expected volume or None)
PARTS = {
    f"cartridge_{n}": (lambda n=n: cartridge.build(n), (params.cap_size[0], params.cap_size[1], params.cart_h + params.cap_t), None)
    for n in params.BOARDS
}
PARTS["head"] = (head.build, head.head_size(), None)
PARTS["led_retainer"] = (led_cap.build, None, None)
PARTS["shuttle"] = (shuttle.build, None, None)
PARTS["frame_tiles"] = (frame_tiles.build, None, None)
PARTS["frame_chart"] = (frame_chart.build, None, None)
PARTS["inserts"] = (inserts.build, None, None)
PARTS["ebox"] = (lambda: ebox.build("E"), (ebox.OUTER[0], ebox.OUTER[1], ebox.OUTER[2] + ebox.LID_T), None)
PARTS["clips"] = (clips.build, None, None)
PARTS["tile"] = (lambda: tile.build("T001"), (25.0, 25.0, 3.0), None)
# name: (generator returning scb.Script that ends with inspect.interference)
INTERFERENCE = {
    f"fit_cartridge_{n}": (lambda n=n: cartridge.fit_script(n))
    for n in params.BOARDS
}
for _n in params.BOARDS:
    INTERFERENCE[f"fit_head_{_n}"] = (lambda n=_n: head.fit_cartridge_script(n))
INTERFERENCE["fit_head_leds"] = head.fit_leds_script
INTERFERENCE["fit_shuttle_head"] = shuttle.fit_head_script
INTERFERENCE["fit_tile_frame"] = frame_tiles.fit_script
INTERFERENCE["fit_assembly"] = assembly.fit_script
for _n in params.BOARDS:
    # the same fit with the collar 0.15 mm bigger all round: a clearance check
    INTERFERENCE[f"fit_cartridge_{_n}_margin"] = (lambda n=_n: cartridge.fit_script(n, margin=0.15))
INTERFERENCE["light_paths"] = head.light_path_script
INTERFERENCE["fit_ebox"] = ebox.fit_script
INTERFERENCE["fit_head_ebox"] = head.fit_ebox_script
INTERFERENCE["fit_ebox_wires"] = ebox.fit_wires_script
INTERFERENCE["fit_head_clips"] = head.fit_clips_script


def run_script(name, script, export=True):
    """Save the script, run it headless, return (ok, results, stderr)."""
    BUILD.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    path = BUILD / f"{name}.json"
    script.save(path)
    cmd = [CLI, "run", str(path), "--results", "--quiet"]
    if export:
        cmd += ["--save", str(BUILD / f"{name}.sc")]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    try:
        results = json.loads(p.stdout) if p.stdout.strip() else None
    except json.JSONDecodeError:
        results = None
    return p.returncode == 0, results, p.stderr


def results_list(results):
    if isinstance(results, dict):
        return results.get("results", [])
    return results or []


def check_part(name, gen, bbox, volume):
    script = gen()
    bodies_made = sorted({c["params"].get("body_name") for c in script.commands} - {None})
    for b in bodies_made:
        script.cmd("body.print_face", body=b, point=prints.PRINT_FACES[b])
    script.cmd("body.print_faces", bodies=bodies_made)
    (OUT / "print").mkdir(parents=True, exist_ok=True)
    script.cmd("file.export", path=str(OUT / "print" / f"{name}.3mf"), bodies=bodies_made,
               lay_on_print_faces=True)
    script.cmd("inspect.measure")
    ok, results, err = run_script(name, script, export=True)
    problems = []
    if not ok:
        return [f"build failed: {err.strip()[-800:]}"]
    steps = results_list(results)
    for i, r in enumerate(steps):
        if isinstance(r, dict) and r.get("warning"):
            problems.append(f"step {i} warning: {r['warning']}")
    faces = next((r for r in steps if isinstance(r, dict) and "all_set" in r), None)
    if not faces or not faces["all_set"]:
        problems.append(f"print faces not all set: {faces}")
    m = steps[-1] if steps else {}
    bodies = m.get("bodies", []) if isinstance(m, dict) else []
    if not bodies:
        problems.append("no bodies measured")
    for b in bodies:
        if b.get("closed") is False:
            problems.append(f"body {b.get('name')} is not closed")
    if bbox is not None and bodies:
        lo = [min(b["bbox"]["min"][k] for b in bodies) for k in range(3)]
        hi = [max(b["bbox"]["max"][k] for b in bodies) for k in range(3)]
        size = [hi[k] - lo[k] for k in range(3)]
        for k, axis in enumerate("xyz"):
            if bbox[k] is not None and abs(size[k] - bbox[k]) > TOL:
                problems.append(f"bbox {axis} {size[k]:.2f}, expected {bbox[k]:.2f}")
    if volume is not None and bodies:
        v = sum(b.get("volume_mm3", 0) for b in bodies)
        if abs(v - volume) > max(1.0, volume * 0.002):
            problems.append(f"volume {v:.1f}, expected {volume:.1f}")
    return problems


def check_fit(name, gen):
    ok, results, err = run_script(name, gen(), export=False)
    if not ok:
        return [f"build failed: {err.strip()[-800:]}"]
    steps = results_list(results)
    if not steps:
        return ["no results"]
    problems = [f"step {i} warning: {r['warning']}" for i, r in enumerate(steps)
                if isinstance(r, dict) and r.get("warning")]
    r = steps[-1]
    for x in r.get("interferences", []):
        problems.append(f"{x['a']} hits {x['b']}: {x['volume_mm3']:.3f} mm3 at {[round(c, 2) for c in x['center']]}")
    for x in r.get("unchecked", []):
        names = f"{x.get('a')} {x.get('b')}".lower()
        # thin paint layers on a solid PCB come in as open surfaces; the PCB itself is checked
        if x.get("reason", "").startswith("open body") and any(k in names for k in SKIN_LAYERS):
            continue
        problems.append(f"not checked: {x}")
    if r.get("checked", 0) == 0:
        problems.append("nothing was checked")
    return problems


def main(names):
    unknown = [n for n in names if n not in PARTS and n not in INTERFERENCE]
    if unknown:
        print(f"unknown check names: {unknown}")
        return 2
    failed = 0
    rules = params.check_rules()
    print(f"rules: D_stop={params.D_stop:.2f} lit_x={params.lit_x:.2f}")
    for rule in rules:
        print(f"FAIL rule {rule}")
        failed += 1
    for name, (gen, bbox, volume) in PARTS.items():
        if names and name not in names:
            continue
        problems = check_part(name, gen, bbox, volume)
        print(("FAIL " if problems else "ok   ") + f"part {name}")
        for p in problems:
            print(f"     {p}")
        failed += bool(problems)
    for name, gen in INTERFERENCE.items():
        if names and name not in names:
            continue
        problems = check_fit(name, gen)
        print(("FAIL " if problems else "ok   ") + f"fit  {name}")
        for p in problems:
            print(f"     {p}")
        failed += bool(problems)
    print("PASS" if not failed else f"{failed} FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
