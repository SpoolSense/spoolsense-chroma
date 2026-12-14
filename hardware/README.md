# SpoolSense Chroma swatch scanner (hardware prototype)

A low-cost USB device that measures the color of printed swatch sidewalls
(45°/0° geometry, CIE Lab D65/2°). This folder is separate from the Chroma
Python package. Nothing here changes Chroma's code or behaviour.

- Design: [`docs/2026-12-08-swatch-scanner-design.md`](docs/2026-12-08-swatch-scanner-design.md)
- LED research and recommendation: [`docs/2026-12-08-led-research.md`](docs/2026-12-08-led-research.md)
- Fixture CAD plan: [`docs/plans/2026-12-08-fixture-cad.md`](docs/plans/2026-12-08-fixture-cad.md)
- Fixture CAD (SolidCraft): [`cad/`](cad/README.md)
- Vendor board models: run `cad/vendor/fetch.sh` (files are not committed)

## Status (2026-12-08)

| Stage | State |
|---|---|
| 1. Research | Done (design section 4, LED research doc) |
| 2. Architecture | Done, design approved |
| 3. Bill of materials | Draft (design section 14). Not verified. **Nothing bought yet.** |
| 4. Fixture CAD | Done: every part, print files, fit checks against the real vendor boards (`python3 cad/check.py` → PASS, `python3 cad/test_cad.py` → all tests OK) |
| 4. LED driver circuit | Not started (a stand-in board is in the CAD) |
| 4. Firmware, host tool, tile generator | Not started |
| 5. Tests, 6. TD1S evidence | Not started |

## Decisions made

- New tiles for this device (not Chroma's TD-1 test swatches).
- Sensors: test both, Adafruit OPT4048 and SparkFun AS7343, in swappable cartridges.
- QT Py RP2040 and the LED driver in a small box screwed to the head.
- Heat-set inserts where screws come out often; self-tapping screws elsewhere.
- No UV LED now (fluorescence test 11 decides later).

## Open: pick these up next

1. **LED pick (Shane).** Recommended: buy both the Seoul SunLike 3030 4000 K and
   the Nichia 519A, and test both. SunLike needs a mini hot plate and Sn42Bi58
   paste. See the LED research doc.
2. **Verify the BOM** (stage 3): part numbers, links and prices. Shane approves
   before buying.
3. **LED driver circuit:** one transistor per LED, current fixed by a resistor.
   65–100 mA for SunLike, 100–350 mA allowed for the 519A (about 150 mA planned).
   Replace the stand-in board in `cad/parts/ebox.py`.
4. **Measure the real parts** before printing (`MEASURE` list in `cad/README.md`):
   LED star size, PTFE disk, chart card and pitch, insert sizes, SunLike height.
5. Offered, not decided: shorten the LED retainer tubes to sit flush with the head.
6. Then: firmware (CircuitPython), host tool, tile generator, tests.
