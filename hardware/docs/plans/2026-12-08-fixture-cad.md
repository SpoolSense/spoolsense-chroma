# Swatch scanner fixture CAD — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Printable, parametric SolidCraft models for the 45°/0° measuring head, the two sensor cartridges, and the sample holders, with automatic geometry and fit checks.

**Architecture:** `params.py` holds every dimension and the derived optical values, with assert rules (plain Python, run before any build). A generator per part (`parts/*.py`) writes a SolidCraft command script (`build/<part>.json`) whose parameters come from `params.py`, so the saved design stays editable in the app. `check.py` rebuilds every part headless with `solidcraft-cli run --results`, compares volume and bounding box, and runs `inspect.interference` against the **real vendor STEP boards** (imported with `file.insert_step`): every interference count must be 0. For live viewing, `tools/sc.py batch build/<part>.json` sends the same script to the open app.

**Tech Stack:** SolidCraft 0.55 (`solidcraft-cli`, MCP bridged to the app), Python 3 standard library. No new dependencies in the Chroma package.

**Spec:** `hardware/docs/2026-12-08-swatch-scanner-design.md` (sections 5, 15, 16). Board facts: `hardware/cad/vendor/README.md`.

## Global Constraints

- Everything lives under `hardware/`. Nothing in `src/`, `tests/`, `pyproject.toml` or `MANIFEST.in` changes.
- Geometry: illumination at 45°, viewing at 0°. Two LEDs opposite each other along X. Viewed spot Ø8 mm. Lit spot 14–16 mm along the LED axis.
- Swatch tiles 25 × 25 × 3 mm, printed standing up, with a cut corner and an embossed ID on an edge.
- Through-hole electronics only; the builder (Shane) is an average solderer. No part needs support material.
- Printed in matte black, except the white backing.
- Units: millimetres. Sample plane is z = 0. The view axis is the z axis. LED axes lie in the XZ plane.
- Values marked `// MEASURE` are estimates. Shane measures the real part before printing the part that uses it.

## Review Focus

1. **Sensor sees light that did not come off the sample** (an LED directly, a lit wall, a board LED, a cable slot leak). Pinned by the view-cone asserts in Task 1 and the collar check in Task 2.
2. **Cartridge swap changes the sensor height.** Both cartridges must put the sensor face at the same height. Pinned in Task 2.
3. **A real part collides** (board connector vs cartridge wall, LED access cut vs cartridge socket, head vs shuttle). Pinned by `inspect.interference` against the real STEP boards in Tasks 2–5 (count must be 0).
4. **A tile or chart sits proud or low**, so the head rocks or the sample plane moves. Pinned by the frame height asserts in Task 4.
5. **A part cannot print without support** (flat ceilings, baffle-ring undersides). Pinned by the overhang rule in each part's steps (45° chamfers) and checked visually in the Task 5 pictures.

---

## File structure

```
hardware/cad/
  params.py            all dimensions, derived optics, assert rules (A1–A11)
  scb.py               small helpers that emit SolidCraft commands (box, cylinder, cone along an axis, named parameters)
  parts/cartridge.py   sensor cartridge + cap, variant "opt4048" | "as7343"
  parts/head.py        measuring head body
  parts/led_cap.py     LED retaining cap
  parts/shuttle.py     sleeve that guides the head + square locating peg
  parts/frame_tiles.py tile frame: tile station, PTFE station, key-peg holes
  parts/frame_chart.py ColorChecker Classic Mini frame with a hole per patch
  parts/inserts.py     backing inserts (black, white) and corner key peg
  parts/tile.py        measurement tile with embossed ID (base for the tile generator)
  parts/assembly.py    all parts placed together, with the vendor STEP boards
  build/               generated scripts (*.json) and saved designs (*.sc), committed
  check.py             builds every part headless, verifies volumes, boxes and interference
  tools/sc.py          MCP client: sends a script to the open SolidCraft app (live view)
  README.md            print settings, what to measure, how to run checks
  vendor/              (exists) fetch.sh
```

### Sample holders: a change from the design doc

Design 5.4 had a chart plate "with one hole per patch, so the head drops onto each patch". The head is about 66 × 36 mm and the patch pitch is about 13 mm, so per-patch head holes overlap. New arrangement (designer's call, update the design doc in Task 4):

- The head sits in a **shuttle**: a sleeve that guides the head up and down, with an arm that ends in one **square peg** (a square peg also fixes rotation).
- Each sample sits in a **frame**. The frame top is the sample plane. The frame has one square hole per target, at target position + peg offset. The head rests on the sample by its own weight. No magnets.

## Fixed numbers (decided here; all live in `params.py`)

| Name | Value | Why |
|---|---|---|
| `D_view` | 8.0 | spec |
| `H_sensor` | 42.0 | sensor face height above z = 0 |
| `z_stop` | 14.0 | field-stop height; LED beams pass under it (see assert A3) |
| `sensor_active` | 1.5 | conservative active width for both sensors |
| `D_stop` | derived ≈ 4.83 | `(D_view - sensor_active*z_stop/(H_sensor-z_stop)) * (H_sensor-z_stop)/H_sensor` |
| `L_led` | 32.0 | LED emitting face to sample centre, along the 45° axis |
| `r_beam_led` | 2.5 | beam void radius at the LED |
| `r_beam_spot` | 5.5 | beam void radius at the sample, perpendicular to the axis |
| `lit_x` | derived ≈ 15.56 | `2*r_beam_spot/cos(45)` |
| `star_d`, `star_t` | 20.0, 1.6 `// MEASURE` | 20 mm LED star board |
| `cart_w`, `cart_h` | 29.2, 12.0 | cartridge outer |
| `fit` | 0.2 | clearance per side for sliding fits |
| `cart_floor` | 2.0 | cartridge floor |
| `h_face` | 4.9 | sensor face height above cartridge floor bottom (both variants) |
| `peg` | 5.0 square, 4.0 long | shuttle locating peg |
| `peg_offset` | [0, -70] | peg position relative to the view axis |
| `tile` | [25, 25, 3], corner cut 4 | spec |
| `backing_t` | 1.0 | |
| `tile_proud` | 0.2 | tile top stands 0.2 above frame top |
| `ptfe_d`, `ptfe_t` | 20.0, 2.0 `// MEASURE` | |
| `chart_card`, `patch_pitch` | [57.2, 82.6, 1.0], 13.0 `// MEASURE` | ColorChecker Classic Mini, 4 × 6 patches |

Board facts (used by the asserts; the fit checks use the real STEP models): OPT4048 25.40 × 17.78 × 1.57, M2.5 holes 2.54 in from corners, sensor at centre, protrudes 0.60, connectors 2.96 tall on both X ends; AS7343 25.40 × 25.40 × 1.51, M3 holes 2.54 in from corners, sensor at centre, protrudes 1.19, connectors 3.04 tall on both X ends, white LED D2 3.2 mm in −X from the sensor.

---

### Task 1: Parameters, script helpers, check harness

**Files:**
- Create: `hardware/cad/params.py`, `hardware/cad/scb.py`, `hardware/cad/check.py`, `hardware/cad/.gitignore` (ignore `out/`, `*.bak`)

**Interfaces:**
- Produces: `params.py` constants from the table, derived `D_stop`, `lit_x`, `led_axis(side) -> (x, y, z)` (unit vector from the sample centre to the LED, side −1 | +1: `(side*cos45, 0, sin45)`), `beam_r(s) -> float`, and `check_rules() -> list[str]` (failed rule names; empty means pass).
- Produces: `scb.Script` with `param(name, expr, comment)`, `box(...)`, `cylinder(...)`, `cone_axis(base, axis, r0, r1, length, op, name)`, `cmd(command, **params)`, `save(path)`; it rejects repeated feature and body names.
- Produces: `check.py` with a `PARTS` table `{name: (generator, expected_bbox_size | None, expected_volume | None)}` and an `INTERFERENCE` list `{name: (script, against)}`; CLI `python3 hardware/cad/check.py [name ...]`, exit 0 only if all pass.

- [ ] **Step 1: Write the failing check.** `check.py` first runs `check_rules()`; then for each part runs its generator, `solidcraft-cli run build/<name>.json --results --save build/<name>.sc --out out/<name>.3mf`, and checks: exit 0, no feature warnings, every body `closed`, bbox size within ±0.5 of expected. For each `INTERFERENCE` entry it runs the script (part + `file.insert_step` of the vendor board, placed), then `inspect.interference {against}`: `count` must be 0 and `unchecked` empty.
- [ ] **Step 2: Run it.** `python3 hardware/cad/check.py` → FAIL: `params.py` missing.
- [ ] **Step 3: Write `params.py`** with the rules: A1 `abs(D_view_core - D_view) < 0.05`; A2 `14 <= lit_x <= 16`; A3 at `z_stop` each beam void is ≥ 2.0 from the view void; A4 the sensor acceptance half-angle through the stop is less than `45 - atan((r_beam_spot - r_beam_led)/L_led)`; A5 the LED pocket does not cross the sensor's view cone.
- [ ] **Step 4: Run.** Expected: PASS with `D_stop ≈ 4.83`, `lit_x ≈ 15.56` printed. Set `L_led = 20`, expect A3 FAIL, restore.
- [ ] **Step 5: Commit.** `git commit -m "feat(hardware): CAD parameters, script helpers and check harness"`

### Task 2: Sensor cartridges

**Files:** Create `hardware/cad/parts/cartridge.py`; modify `check.py`.

**Interfaces:**
- Produces: `build(name) -> Script` for `name` in `"opt4048" | "as7343"`, bodies `Cartridge` and `Cap`. Origin: centre of the floor bottom. `board_matrix(name)` = the 3×4 matrix that places the vendor STEP board face-down with its sensor face at `(0, 0, h_face)`.

- [ ] **Step 1: Failing checks.** `PARTS`: `cartridge_opt4048`, `cartridge_as7343` with bbox `[29.2, 29.2, 12.0]`. `INTERFERENCE`: each cartridge vs its board STEP at `board_matrix(name)`.
- [ ] **Step 2: Run.** → FAIL.
- [ ] **Step 3: Implement.** Floor `cart_floor` with a central view hole Ø4.0; four posts at the board holes, height `h_face - cart_floor + protrusion` (3.5 / 4.09), pilot Ø2.1 (M2.5) / Ø2.5 (M3); light collar ID 3.6, OD 5.2, top 0.4 below the sensor face; walls 1.6; +X cable slot 8 wide; key = 3 mm × 45° chamfer on the −X −Y vertical corner; press-fit cap. Rules A6 post ≥ `tallest_under + 0.3`; A7 same sensor face height for both variants.
- [ ] **Step 4: Run.** Expected: PASS, interference count 0 for both.
- [ ] **Step 5: Live build** in the app (`tools/sc.py batch build/cartridge_opt4048.json`) for Shane to watch. **Commit.**

### Task 3: Measuring head and LED cap

**Files:** Create `hardware/cad/parts/head.py`, `hardware/cad/parts/led_cap.py`; modify `check.py`.

**Interfaces:**
- Consumes: `cartridge.build`, `led_axis`, `beam_r`.
- Produces: `build() -> Script` with body `Head` (origin on the view axis, bottom face z = 0), `head_size() -> (x, y, z)`, `socket_floor_z = H_sensor - h_face`; `led_cap.build()` with body `LedCap`.

- [ ] **Step 1: Failing checks.** `PARTS`: `head` with bbox `head_size()`. `INTERFERENCE`: head vs both cartridges seated at `socket_floor_z` (each with its board); head vs two LED star bodies (cylinder `star_d` × `star_t` on each axis at `L_led`).
- [ ] **Step 2: Run.** → FAIL.
- [ ] **Step 3: Implement the head:** a box minus the view void (cone r 5.0 at z 0 to r 2.6 at `z_stop`); stop aperture `D_stop`, 1.0 long, 45° chamfer below; baffle tube ID 8 to the socket floor with two rings ID 5.5 (45° chamfer under each); two beam voids (cones `beam_r(s)`, s 0 → `L_led`); star pockets Ø`star_d + 2*fit`, depth 2.0; access cylinders r 12 from s = `L_led + 2` outward; cartridge socket with matching key; +X cable slot open to the top; two M3 pilots per LED. Rule A8: access cylinders clear the socket walls by ≥ 1.0.
- [ ] **Step 4: Implement `led_cap`:** ring that clamps the star, centre hole Ø8, two M3 clearance holes.
- [ ] **Step 5: Run.** Expected: all PASS. **Live build**, then a section view screenshot along XZ. **Commit.**

### Task 4: Shuttle, frames, inserts, tile; design doc update

**Files:** Create `parts/shuttle.py`, `parts/frame_tiles.py`, `parts/frame_chart.py`, `parts/inserts.py`, `parts/tile.py`; modify `check.py`; modify the design doc 5.1 ("Light-tight" bullet) and 5.4.

**Interfaces:** Consumes `head_size()`. Produces bodies `Shuttle`, `FrameTiles`, `FrameChart`, `BackingBlack`, `BackingWhite`, `KeyPeg`, `Tile`. Frame top is z = 0.

- [ ] **Step 1: Failing checks.** `PARTS`: `tile` `[25, 25, 3]`, `backing` `[25, 25, 1]`, others None. `INTERFERENCE`: shuttle vs head (head at z = 0); tile + backing vs frame (seated).
- [ ] **Step 2: Run.** → FAIL.
- [ ] **Step 3: Implement.** Shuttle: sleeve inner `head_size().xy + 2*fit`, height 12, walls 3; arm to a 5 × 5 square peg, 4 long, at `peg_offset`. Tile frame: station T at the origin (cut-corner pocket, depth `tile.z + backing_t - tile_proud`, two Ø3.2 key-peg holes for 0° and 90°); station W at x = +80 (PTFE pocket, depth `ptfe_t - 0.2`); a 5.2 square hole per station at station + `peg_offset`. Chart frame: pocket from `chart_card`, one square hole per patch at patch + `peg_offset`, 4 rows (Y) × 6 columns (X), wide enough that the whole head footprint rests on the frame for every patch. Tile: 4 mm corner cut, ID embossed 0.4 on the narrow edge opposite the cut. Rules A9 tile top − frame top = `tile_proud`; A10 ≥ 3.0 wall between square holes; A11 layer lines run along X in the 0° key position.
- [ ] **Step 4: Update the design doc** (5.1, 5.4): shuttle and frames, "Designer's call, from the CAD stage".
- [ ] **Step 5: Run.** Expected: all PASS. **Live build. Commit.**

### Task 5: Assembly, print files and build notes

**Files:** Create `parts/assembly.py`, `hardware/cad/README.md`; modify `check.py`, `hardware/README.md`.

- [ ] **Step 1: Assembly** with the vendor boards in place; one run of `inspect.interference` over everything: count 0.
- [ ] **Step 2: Print files.** Each printed body gets `body.print_face`; export 3MF with `lay_on_print_faces: true` to `out/print/`; `body.print_faces` must say `all_set: true`.
- [ ] **Step 3: Pictures.** `solidcraft-cli snapshot` iso and an XZ section (`--section`) to `out/`. Look at both: light paths clear, nothing floating, no flat ceiling without a chamfer.
- [ ] **Step 4: README.** Print settings per part (orientation, 0.2 mm layers, matte black, no supports), the `MEASURE` list and how to measure each, screws (4× M2.5×6, 4× M3×6, 4× M3×8), how to run `check.py` and how to watch a build live.
- [ ] **Step 5: Run** `python3 hardware/cad/check.py`. Expected: all PASS. **Commit**, push, update PR #52. Review before marking ready.
