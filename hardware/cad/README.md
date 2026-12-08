# Fixture CAD (SolidCraft)

Parametric models for the swatch scanner prototype. Python generators write
SolidCraft command scripts; `check.py` builds them headless, checks them, and
writes the print files.

## Run the checks and make the print files

```
hardware/cad/vendor/fetch.sh          # once: vendor board models
python3 hardware/cad/test_cad.py      # rules and generators (fast)
python3 hardware/cad/check.py         # every part and fit check (a few minutes)
```

- Print files (laid on their print faces): `hardware/cad/out/print/*.3mf`
- Editable designs: `hardware/cad/build/*.sc` (open them in SolidCraft)
- Fit checks run SolidCraft's interference check against the **real** vendor
  STEP boards. Every one must find nothing.

## Watch a build live in SolidCraft

1. In SolidCraft: Preferences → Assistant → Agents through MCP → turn on
   "Let AI agents connect".
2. Quit SolidCraft if it is open. Then start it with its control port:
   `open -a SolidCraft --args --control 7878` (the port is read only at start-up)
3. `python3 hardware/cad/tools/sc.py batch hardware/cad/build/head.json`

Staged live builds (same app connection):

- `python3 hardware/cad/tools/live.py head`: the head, built step by step
- `python3 hardware/cad/tools/live.py inside`: the parts inside the head
- `python3 hardware/cad/tools/live_ebox.py`: electronics box options side by side, new tab
- `python3 hardware/cad/tools/live_full.py`: the full assembly with screws and inserts (`--replace` reuses the tab)
- `python3 hardware/cad/tools/live_wires.py`: draws the LED wires (red) and the sensor cable (blue) in the open full assembly (visual only)

## Change a size

All sizes live in `params.py`. Change a value, then run `check.py`. The rules
(A1–A11) stop a value that breaks the optics or the fits.

## Measure before you print

These are estimates (marked `MEASURE` in `params.py`):

| Value | What to measure | Used by |
|---|---|---|
| `star_d`, `star_t` | LED star board diameter and thickness | head (LED seat), retainer |
| `LED_519A` | LED height on the star. The CAD draws the 519A. A SunLike 3030 is lower and flat, so its light starts 1–2 mm further from the sample. No rule checks this (see `docs/2026-12-08-led-research.md`) | drawing only; check the lit spot with the real LED |
| `ptfe_d`, `ptfe_t` | PTFE disk diameter and thickness | tile frame |
| `chart_card` | ColorChecker Mini card width, height, thickness | chart frame |
| `patch_pitch` | centre-to-centre distance between patches | chart frame |

## Print settings

All parts: matte black PLA (backing: print one black, one white), 0.2 mm layers,
no supports. The print files are already laid on the right face.

| Part | File | Prints on | Notes |
|---|---|---|---|
| Head | `head.3mf` | bottom face | the LED bores and beam paths are 39–45° overhangs; small, they print without support |
| Cartridge ×2 | `cartridge_opt4048.3mf`, `cartridge_as7343.3mf` | floor | cap prints plate-down, lip up |
| LED retainer ×2 | `led_retainer.3mf` | tube end | print two |
| Shuttle | `shuttle.3mf` | sleeve top | peg points up |
| Tile frame | `frame_tiles.3mf` | bottom | |
| Chart frame | `frame_chart.3mf` | bottom | measure the chart first |
| Inserts | `inserts.3mf` | flat | backings and key peg |
| Tile | `tile.3mf` | its −Y edge | standing up, so the measuring face is a sidewall |

## Screws, inserts and parts

Heat-set inserts (brass, pressed in with a soldering iron) go where a screw is
taken out often or goes into the head. Everywhere else, self-tapping screws cut
their own thread in the printed pilot hole.

| Qty | Part | Holds |
|---|---|---|
| 4 | M3 heat-set insert (hole Ø4.0, 5.7 long) | head top (cartridge cap, 2), head back (box, 2) |
| 2 | M2.5 heat-set insert (hole Ø3.6, 4 long) | box lid posts |
| 2 | M3 × 6 machine screw | cartridge cap → head inserts |
| 2 | M3 × 8 machine screw | box → head inserts |
| 2 | M2.5 × 8 machine screw | box lid → inserts |
| 2 | M3 × 10 self-tapping | wire clips |
| 4 | M2.5 × 6 self-tapping | OPT4048 board in its cartridge |
| 4 | M3 × 6 self-tapping | AS7343 board in its cartridge |
| 4 | M2 × 5 self-tapping | LED driver board in the box |

Insert hole sizes are typical (Ruthex); check the pack you buy and change
`INSERTS` in `params.py` if it differs. `python3 -c "import hardware; print(hardware.bom())"`
(run in `hardware/cad`) prints this list from the model.

Other parts:
- 1–2 small zip ties: cables at the box's cable exit
- Black electrical tape: cover the OPT4048 board's power LED
- AS7343 board: cut jumper JP3 (WLED) and JP1 (power LED) with a hobby knife
- LED retainers push in behind the LED stars (friction ribs); no screws
- The QT Py is held by the two ribs under the box lid; no screws
