# Orca mixed-filament format

Chroma targets mainline OrcaSlicer **2.5.3** using its published-3MF import
workflow. The FullSpectrum fork and older fixed-printer export are not the
current target. [Opening and validation status](orca-export.md)

## Published settings

The core model XML carries four metadata entries:

- `orca_published`: `1` identifies the published project.
- `orca_published_keys`: JSON list of published process keys, currently
  `enable_mixed_color_sublayer`.
- `orca_published_material_keys`: JSON records describing which material fields
  are published for each zero-based slot. Physical slots publish type and color;
  virtual slots publish color and the mixed-filament fields.
- `orca_published_config`: newline-separated `key = value` settings containing
  colors, mixed flags, component IDs, fractional ratios and disabled gradients.

Physical filaments precede virtual ones. Mixed component IDs are one-based
physical slots; shares are fractions totaling one. For example `1,2,3` and
`0.31,0.28,0.41` describe a three-slot recipe. Recipe arrays use the delimiters
expected by each Orca option; preserve empty entries for physical slots.

Part `extruder` metadata and triangle paint assignments reference the exported
slot layout. Orca's published-file receiver relocates those references when it
maps the physical materials into the recipient's palette. The file publishes
no printer preset, bed geometry, nozzle diameter or machine G-code.

## Regression fixture

The original [painted cubes](../tests/fixtures/conversion/README.md) exercise
external mesh parts, transforms and subdivided paint. The checked-in
`orca-published.json` records expected published metadata, and `model.json`
records expected assignments. Tests compare these normalized goldens and
round-trip the resulting geometry and colors through the reader.

The format follows the pinned
[OrcaSlicer v2.5.3 source](https://github.com/OrcaSlicer/OrcaSlicer/tree/v2.5.3).
GUI import has verified retained recipient settings and relocated recipe slots.
Runtime part/paint relocation and slicing of that portable import still need
verification; the structural goldens do not establish those results.
