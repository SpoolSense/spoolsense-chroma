# Universal color reference

The default model is a numbered, 16-color visual comparison. Its fixed sRGB
targets do not change with a user's filament brand, slot count or printer.
Every target goes through the normal solver. Black and white are exact digital
endpoints, not instructions to use particular physical slots.

## Why these targets

Use a spread of hues, pale colors and neutrals to expose different weaknesses.
RGB and CMY cover the major hue families; orange, purple and teal sample between
them. Pink and brown add light and dark chromatic targets. Black, dark gray,
middle gray, light gray and white reveal brightness and neutral-color shifts.
Including both chromatic and neutral patches follows the broad comparison
principle used by [Calibrite's ColorChecker Classic](https://calibrite.com/us/product/colorchecker-classic/).
This is an original selection, not a reproduction of that chart.

The chromatic targets are deliberately moderate rather than exclusively the
fully saturated sRGB corners. A screen color can lie outside the available
filaments' gamut. A chart made entirely from extreme colors would confound that
limit with errors in the mixing prediction. The endpoints remain useful tests
of the lightest and darkest available results.

[Prusa's ColorMix research](https://blog.prusa3d.com/our-new-open-source-colormix-model-in-prusaslicer-and-easyprint_136079/)
describes optical sidewall mixing through alternating filament layers and
measures departures from simple theoretical mixing. That motivates upright
faces and comparison of several hue and brightness regions. It does not
validate Chroma's particular colors, geometry or predictions for another spool.

These are fixed project reference colors, not certified colorimetric standards.
A hex value defines a digital target, not a measured physical sample. Matching
an uncalibrated monitor or photograph is not a reliable accuracy measurement.

## Numbered color key

| Number | Target | sRGB hex |
| --- | --- | --- |
| 1 | Cyan | #159EBB |
| 2 | Yellow | #E8C839 |
| 3 | Magenta | #C43F83 |
| 4 | Black | #000000 |
| 5 | White | #FFFFFF |
| 6 | Red | #E53935 |
| 7 | Green | #43A047 |
| 8 | Blue | #3949AB |
| 9 | Orange | #FB8C00 |
| 10 | Purple | #8E24AA |
| 11 | Light pink | #F4B6C2 |
| 12 | Gray | #808080 |
| 13 | Teal | #398F89 |
| 14 | Brown | #865D43 |
| 15 | Light gray | #BFBFBF |
| 16 | Dark gray | #505050 |

## Geometry and printing

Sixteen 8 × 8 × 6 mm towers form a 4 × 4 grid on one continuous
80 × 80 × 1.2 mm white base: 7.2 mm overall height. Raised black numbers sit
in front of each tower. The base and numbers use the existing white and black
targets, so conversion still uses the loaded palette. In model coordinates,
rows run left to right, from low Y to high Y: 1–4, 5–8, 9–12, 13–16.
The separate **Download test swatches** workflow still produces individual tiles
for arbitrary selections of colors.

Six millimeters halves the previous tower height while retaining upright faces.
This is a compact screening choice, not an experimentally established minimum
for every layer height and mixing sequence. Inspect the sliced sidewalls to
confirm that the chosen process produces repeated color alternation. A taller
test may be needed if too few repetitions fit. Purging and tool changes can
dominate print time; shorter geometry does not promise a proportional time saving.

Load the reference, enter the filaments actually available, and convert it for
the intended slicer. Review slot mapping, nozzle, process and placement before
printing. Keep the towers upright. Compare vertical faces under consistent
lighting and at a consistent viewing distance. Use the numbers and recipe key
to identify samples without relying on red/green distinctions.

For quantitative calibration, separately print known single-filament controls
and fixed-ratio blends, measure their sidewall Lab values, and reserve samples
for validation. The universal reference alone does not fit a calibration model.
Initial Bambu reference prints have been reviewed visually. Controlled sidewall
measurements and validation across printers and spools remain outstanding.

## Reproducibility

`src/spoolsense_chroma/reference.py` defines the targets. Run
`.venv/bin/python tools/generate_reference.py` to regenerate
`examples/color-test/chroma-color-reference.3mf` and its text/JSON keys. The
legacy `chroma-cmykw-test-rack.3mf` path contains the same updated reference.
`/api/demo.3mf` serves these same bytes. Source geometry carries no printer
preset; the selected converter determines the exported project format.
