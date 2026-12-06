# CMYKW Color-Mix Converter: Project Brief

Historical project brief. See release-readiness.md for current implementation and validation status.

## Goal

Build a locally hosted tool that converts a multicolor 3MF into a project where every color is a **mixed (virtual) filament** made from 5 physical filaments (Cyan, Magenta, Yellow, Black, White), using **measured colors of any brand** (Sunlu first) instead of only Bambu filaments.

It competes with colourmagic.app, which only offers two Bambu filament sets (PLA Palette CMYKW, PLA Basic CMYW+K) and picks mixes from Bambu's measured recipes. Its "use my own Studio project" option copies filament settings, but its page does not say it recomputes mixes from those colors.

## Decisions already made

- **Hosting:** local first. GitHub repo comes after a working prototype.
- **Target slicers:** Bambu Studio and OrcaSlicer. PrusaSlicer is out of scope for now.
- **Primary test printer:** Bambu Lab P3C (toolchanger, 5 loaded tools, 0.4 mm nozzles, Bambu Studio). P3C slot order in my setup: 1 Cyan, 2 Yellow, 3 Magenta, 4 Black, 5 White.
- **Filament brand to support first:** Sunlu. On the P3C these show in Studio as Generic PLA (Bambu has no Sunlu profiles for its newer printers), which is fine because the print only cares about slot mapping.

## Components

1. **Color DB sync**
   - Source: filamentcolors.xyz public API, root `https://filamentcolors.xyz/api/`. Open source: github.com/itsthejoker/filamentcolors.xyz (Django REST).
   - Data per swatch: manufacturer, product/color name, filament type, CIELAB (measured with a CHNSpec DS-220 colorimeter), hex derived from Lab. No transmission distance (TD).
   - Scheduled sync (cron or systemd timer) into SQLite. Store the raw JSON plus normalized columns. Track `last_synced` and only fetch what changed if the API allows it.
   - Be polite: low frequency (daily or weekly), cache, and **credit filamentcolors.xyz in the UI and README** (the maintainer asks for credit).
   - Allow manual entries/overrides (own colorimeter or TD1S readings), and keep them separate from synced data so a sync never overwrites them.

2. **3MF reader**
   - 3MF is an open standard (zip of XML). Core mesh is portable; slicer data lives in extra files inside the zip.
   - Bambu/Orca: project settings and per-object/part filament assignment live under `Metadata/` (e.g. `project_settings.config`, `model_settings.config`). Painted regions are per-triangle attributes in the model XML. **Verify all of this against real files before relying on it.**
   - Input sources to support: Bambu Studio, MakerWorld, OrcaSlicer 3MFs. Extract every distinct target color, and which parts/regions use it.

3. **Mixing model + solver**
   - For each target color, search 2- and 3-filament ratios from the user's 5 filaments and minimize ΔE2000 in Lab. Also check whether a single plain filament is closer than any mix.
   - Report ΔE per color. Flag out-of-gamut colors (colourmagic uses roughly ΔE > 15 as "prints duller than on screen").
   - Prediction models, in order of preference to evaluate:
     - Prusa's open-source ColorMix model (PrusaSlicer 2.9.6 / EasyPrint, May 2026), calibrated against measured FDM prints. Related: prusa3d.github.io/prusa-fdm-mixer (accepts Lab measurements, has a printable swatch). **Check the license before reusing code.**
     - Rahb's filament-mixer (polynomial pigment model trained on Mixbox). The optional implementation matches the pinned Bambu/Orca polynomial fallback. Orca can prefer measured lookup entries, so this does not establish universal preview parity. See color-prediction.md.
   - Make the model pluggable. Later add a calibration mode: user prints a swatch grid, enters measured Lab per tile, and the tool fits a correction or uses a measured lookup table for that filament set.
   - Ratio granularity must match what each slicer can express. Find this out from real files.

4. **3MF writers**
   - **Bambu Studio first.** Mixed filament support since Studio 2.5.3 ("Add Mixed Filament"). Writer must add the 5 physical filaments as filaments 1-5 with their measured hex colors, add one mixed filament per target color, remap parts/painted regions to the mixed filaments, and set the process (P3C 0.20 mm Standard with **Mixed color sublayer** on, variable layer height off).
   - **OrcaSlicer second.** Color mixing appeared in the OrcaSlicer 2.5 Alpha (Oct 2026). The Snapmaker Orca FullSpectrum fork (github.com/ratdoux/OrcaSlicer-FullSpectrum) also has mixed filaments. Its model: virtual filaments are extra filament IDs after the physical ones, each storing a recipe (which physical filaments, what ratio). Its format may differ from mainline Orca. Determine which one to target.
   - Mixed-filament config keys are **undocumented**. Reverse-engineer them (see next section).

5. **Local web UI**
   - Upload 3MF (processed locally), choose target slicer + printer, pick 5 filaments from the DB (search by manufacturer/type/color), see a table of target color vs. chosen recipe vs. predicted color vs. ΔE, allow per-row overrides, download the converted 3MF.
   - Also offer a "print test swatch" export of the chosen recipes before a long print.

## Advanced: extended palettes beyond CMYKW

Do not hard-code 5 filaments. The physical palette is a list of N filaments, limited by the printer's slot count.

**Requirement: configurable palette capacity.** The UI supports up to 16 physical filaments, including nine-slot setups. Extra filaments can be picked from a color database or entered manually and can be removed. The solver considers every loaded slot, and the writer validates the selected slicer's combined physical/mixed capacity. Palette capacity does not imply support for a new printer preset.

Default suggestions to show when adding a slot (from gamut reasoning: side-wall layer alternation averages like additive mixing, so CMY pairs land on pale secondaries and the saturated R/G/B corners are out of reach):
1. Red, warm/orange-leaning (biggest common gap: skin, food, wood, warm browns, holiday red; with Y gives strong oranges)
2. Blue, deep/pure (second biggest gap: navy, deep blue, violet with M)
3. Green (smallest of the three gaps since C+Y mixes best; useful for foliage-heavy models)
4. Grey (adds no gamut; reduces K/W striping and tool changes on neutral-heavy models)

These are rule-of-thumb defaults. Once the DB has measured Lab for the user's actual filaments, the palette advisor should replace them with a per-model ranking.

- **Spot / extended-gamut colors:** let the user add filaments like Red, Orange, Green, Blue or a skin tone alongside CMYKW. CMY mixing produces dull reds and oranges, and an extra Red widens the gamut where CMY is weakest (same idea as extended-gamut CMYK+OGV printing).
- **Slot limits:** my P3C has 7 tool slots (slots 6 and 7 are empty in my current setup, so 2 extra colors are possible). Read the slot count from the printer profile; don't assume 5.
- **Solver changes:** for each target color, consider plain filaments plus 2- and 3-filament mixes over all N. Make sure the search stays fast (N=7 gives 21 pairs and 35 triples before ratios). Optionally cap recipe size per target.
- **Palette advisor:** given a model, rank which extra filament (from the color DB, e.g. "Sunlu PLA+ Red") would most reduce total or worst-case ΔE across the model's colors, weighted by the surface area each color covers. Show before/after ΔE.
- **Swap-count awareness:** more physical filaments means more tool changes and more purge. Show estimated filament changes per recipe set, and offer a "minimize swaps" option that prefers recipes sharing filaments.
- **Black handling:** treat K as optional. Allow CMYW-only palettes and use K in mixes for shading when present.

## First task in the new session: reverse-engineer the Bambu format

I have two files in hand:
- the original multicolor `grinch` 3MF (from MakerWorld)
- `grinch (1)_cmykw.3mf`, converted by colourmagic, which opens and prints correctly on the P3C in Bambu Studio

Steps:
1. Unzip both and diff the file lists and the `Metadata/*.config` files.
2. Find the keys that define mixed filaments (filaments 6 and 7 appear in the converted project as e.g. "1 45% + 3" and "2 35% + 3"), the ratio encoding, the Mixed color sublayer flag, and how parts/painted triangles reference filament IDs.
3. Also create a small mixed-filament project by hand in Bambu Studio (2 physical + 1 mixed, one cube) and save it as a minimal reference fixture.
4. Repeat for OrcaSlicer once the Bambu writer works.

Keep these files as test fixtures in the repo (`tests/fixtures/`).

## Milestones

1. Color DB sync working; can query Sunlu PLA/PLA+ swatches.
2. 3MF reader extracts target colors from the grinch file.
3. Solver produces a recipe table with ΔE for a chosen 5-filament set.
4. Bambu writer: converted file opens in Bambu Studio, slices, and filament mapping shows filaments 1-5 as the only physical ones.
5. Test print on the P3C: swatch grid, then a real model.
6. Local web UI.
7. OrcaSlicer writer.
8. Extended palettes (CMYKW + Red etc., up to the printer's slot count) and the palette advisor.
9. Calibration mode (measured swatch input).
10. Clean up and publish to GitHub.

## Suggested stack (open to change)

- Python 3 backend (zipfile, lxml, numpy, colormath or colour-science for Lab/ΔE2000), FastAPI, SQLite.
- Simple frontend served by the backend. No upload to any external service.
- pytest with the fixture 3MFs; a golden-file test that round-trips a conversion.

## Known pitfalls

- Bambu Studio's mix preview does not match printed reality. Always validate with printed swatches.
- CMY mixing never gives a true black (bluish grey), which is why K is loaded as a fifth filament.
- Base colors vary spool to spool and batch to batch. Treat database colors as a starting point.
- Translucency (TD) affects how alternating layers blend, and filamentcolors.xyz has no TD data. A BIQU AJAX TD1S (~$85) can measure hex + TD from raw filament, if needed later.
- When sending the print, Studio auto-maps filaments by type and color. If the slot profiles don't match (e.g. "PLA" vs "PLA Basic"), the mapping can go wrong. On my first print, black printed where cyan was intended. Users must check the mapping in the Send print job dialog.
- All physical filaments should be the same material (all PLA or all PLA+).

## References

- colourmagic.app: the competitor; read its page for the feature set
- filamentcolors.xyz and its API/GitHub repo
- Bambu Studio 2.5.3 release notes (Color Mixing; recommends 0.12 mm base / 0.2 mm mixed layer for a 0.4 mm nozzle)
- Prusa ColorMix blog post: blog.prusa3d.com "our new open source colormix model in prusaslicer and easyprint"
- github.com/ratdoux/OrcaSlicer-FullSpectrum
- All3DP: OrcaSlicer 2.5 Alpha color mixing article (Oct 2026)
