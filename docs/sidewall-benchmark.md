# Printed sidewall benchmark

`tools/benchmark_sidewalls.py` compares fixed models against camera estimates
from development plates A, B, and C and writes a local JSON report. Plate D is
reserved for validation.

```sh
uv run --no-sync python tools/benchmark_sidewalls.py sidewall-samples.json \
  --output sidewall-comparison.json --white-slot 5 --black-slot 4
```

The input has `schema_version: 1` and a `views` array. Include these fields in each view.

- `id` and `plate` (`A`, `B` or `C`).
- `filaments` lists the physical palette, with `slot` (one-based), `hex`
  and `td_mm`. Use `null` for unknown TD.
- `samples` lists the `sample_id`, `physical_slots`, `ratios`, and `camera_hex` for each
  photographed side face. Include one pure-filament control per slot in every
  view. Pure controls supply input colors and are excluded from mixture scores.

Views of the same plate must use the same sample IDs, recipes and scanner
palette. Use distinct sample IDs for different plates. Set the top-level
`statistic` to describe the sampling method. Record each photo's SHA-256 in its view's `source_sha256`. The CLI also records a hash
of the input JSON so separate mean and median runs can be traced.

Convert the photograph's color profile to sRGB before sampling. Select vertical
faces, avoid tops, edges and glare, and retain the sampling locations. Compare
linear-light pixel averages with median samples in separate runs. Visible bands can
make a median follow the dominant band. Keep the
photos and their sampling records locally with the print settings and recipe key.

The report compares scanner inputs with pure-print colors from the same photo.
Each is evaluated with the existing n=3 model, the TD experiment and fixed
color-only sensitivity controls. Raw camera values and a linear-light white
normalization are reported separately, including normalization clipping.
Black-containing mixtures are reported separately because one dark, opaque
spool can make a darkening adjustment appear to validate TD. The n=4 and
lightness-based controls are exploratory comparisons chosen after inspecting
development results.

The error metric is RMSE in encoded camera RGB channels on a 0–255 scale.
Lighting, camera processing, and the shared photo used for the input colors can
favor a model. Treat multiple views of one plate as repeated observations. The
report averages views within each plate and gives each plate equal weight.

Freeze candidate settings before comparing against a separate validation print.
New recipes on the same spools test recipe prediction. Additional spools that
separate color from opacity are needed to test whether a TD rule generalizes.
Camera-derived color estimates must stay distinct from independently measured
Lab in a print calibration profile.

The development study is tracked in [issue #36](https://github.com/SpoolSense/spoolsense-chroma/issues/36).
