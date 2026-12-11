# Experimental sidewall prediction API

The default for `POST /api/solve` is `color-only`. The same prediction settings
apply to `POST /api/swatches` and to the JSON `settings` form field for
`POST /api/convert`. The extra-color advisor supports color-only prediction.

## Transmission distance

For the fixed scanner-input model, use:

```json
{"prediction": {"mode": "td1s-sidewall"}}
```

Supply the TD1S device-reported `hex` and `td_mm` on each filament. This mode uses
hex even if the filament also has independent measured Lab. It needs neither
`response_profile` nor `print_context`. Optical tuning fields are rejected;
the versioned rule is fixed. Results and exports identify `td1s-layer-v1`.
An active slot without TD uses Yule–Nielsen n=3 with the reported hex values for
the entire recipe. See [scanner sidewall prediction](scanner-sidewall-prediction.md)
for the fitted rule, development evidence and limits.

The separate, earlier TD sensitivity experiment remains available:

To try TD prediction, include this field in a solve request and supply
`td_mm` on each filament for which a transmission distance is available.

```json
{"prediction": {"mode": "td-experimental", "effective_path_mm": 0.2, "cross_band_fraction": 0.5}}
```

The example shows the defaults. The model assumes 5% transmission at the
reported TD and exponential attenuation over the effective path (greater than
0 and at most 5 mm). The cross-band fraction (0 to 1) controls how much a
neighboring band influences the estimate. Both values describe optical
assumptions. Zero TD means opaque. An unknown TD in any participating slot
selects the color-only estimate for that recipe.

## Printed spool response

Send `prediction` as `{"mode": "spool-response"}` with a `response_profile`
and the active `print_context`. To validate the profile alone, POST the profile
object to `/api/response-profile/inspect` to receive its normalized form.

The profile requires integer `schema_version` 1, model `spool-response-n3-v1`,
provenance `camera-estimate`, a `name`, and an `evidence` description. Its
`context` records the printer, process, nozzle and layer height in millimeters,
slicer, and ordered spool IDs. Copy the original filament records into its
`filaments` array. In the same slot order, supply one `response` entry per
filament, such as `{"hex":"#808080","optical_factor":1.0}`. Each entry gives a
photo-derived endpoint and a relative optical weight from 0.02 through 50.
The active context and ordered filament data must match the profile. Filament
display names may change.

## Reading results

Each recipe reports its `prediction_source` and a `color_only_comparison` for
the same physical ratios. The comparison's `input_basis` is `scanner-hex` in
TD1S mode, matching its missing-TD fallback. In other modes it is `palette`,
which uses measured Lab when available and hex otherwise. With a matching
calibration profile, an exact measured lookup recipe takes precedence over the
prediction models.
Photo estimates and TD assumptions alone do not establish physical accuracy.

The solver uses the selected model to rank recipes. Optical adjustments leave
the physical slot shares of each candidate intact. The original filament
colors, Lab provenance, and TD readings remain in the export alongside the
recipe estimates. API-generated 3MFs record this information in
`Metadata/chroma_prediction.json`. Swatch bundles also include a recipe key.
