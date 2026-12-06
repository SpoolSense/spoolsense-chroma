# Supported mix ratios

Checked against Bambu Studio **2.9.2.62** and OrcaSlicer **2.5.3** source.
No desktop settings were changed for this check.

Both `MixedFilamentDialog.cpp` implementations set `MAX_COMPONENTS = 3` and
`MIN_COMPONENT_RATIO = 10`. Their manual ratio editors parse integer percentages,
clamp each component to at least 10%, and rebalance the other shares to total
100%. The two-component maximum is consequently 90%; with three components it
is 80%. The slider also rounds to integer percentages. Thus 10% is a minimum
share, not a required percentage increment: 15/85 is editor-representable.

- [Bambu's versioned editor source](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/src/slic3r/GUI/MixedFilamentDialog.cpp)
- [Orca's versioned editor source](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/slic3r/GUI/MixedFilamentDialog.cpp)

Orca's archive validator accepts positive floating-point ratios of matching
length, which is broader than its editing interface. Chroma deliberately uses
the narrower editor-compatible domain: one plain filament, or two/three
components with at least 10% each. The solver's 5/10/20/25/50 percentage-point
grids all stay within that domain. A 5% search may find 15/85 but cannot emit
5/95. The writer rejects a mixed component below 10%, including calls that bypass
the solver. The UI uses a 10% grid by default.

[Orca validation source](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/libslic3r/FilamentMixer.cpp)
contains `try_parse_mixed_ratios_strict` and `validate_mixed_filament_params`.

The archive stores relative shares in `filament_mixed_sublayer_ratios`, for
example `0.4,0.6`, with physical component indices in
`filament_mixed_components`. These are not nozzle settings or explicit toolpaths.
The slicer implements them through mixed-color layers/sublayers. Integer recipe
percentages do not establish the resulting physical layer thickness or optical
accuracy. Sliced previews and actual upright swatches still need validation at
the selected nozzle, layer height and filament combination.
