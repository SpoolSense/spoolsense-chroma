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
2. `python3 hardware/cad/tools/sc.py batch hardware/cad/build/head.json`

## Change a size

All sizes live in `params.py`. Change a value, then run `check.py`. The rules
(A1–A11) stop a value that breaks the optics or the fits.

## Measure before you print

These are estimates (marked `MEASURE` in `params.py`):

| Value | What to measure | Used by |
|---|---|---|
| `star_d`, `star_t` | LED star board diameter and thickness | head (LED seat), retainer |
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

## Screws and parts

- 4× M2.5 × 6 self-tapping (OPT4048 board), 4× M3 × 6 self-tapping (AS7343 board)
- AS7343 board: cut jumper JP3 (WLED) and JP1 (power LED) with a hobby knife
- OPT4048 board: cover its power LED with a small piece of black electrical tape
