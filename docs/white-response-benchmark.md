# White filament response benchmark

Two white filaments can have the same reported RGB and produce different
colors in a printed mixture. Use this development benchmark to estimate how
much changing one white spool's contribution to a blend improves agreement
with sidewall photographs under the sampled print and imaging conditions.

The benchmark applies the Yule–Nielsen model with exponent 3. For a physical
white fraction `f` and a positive response factor `q`, the model uses
`f*q / (f*q + 1-f)` as the optical white weight. The reference prediction
uses `q = 1`. The factor describes the photographed mixtures and leaves
the recipe percentages unchanged. The measured transmission distance (TD)
is report metadata. The fit uses photo-derived RGB and performs no TD
calibration.

```sh
uv run --no-sync python tools/benchmark_white_response.py white-response.json \
  --output white-response-report.json
```

Use a JSON object with these fields.

| Field | Contents |
| --- | --- |
| `schema_version` | Set to `1`. |
| `palette` | Array of objects with a contiguous one-based integer `slot` and a six-digit sRGB `hex` color. |
| `white_slot` | Palette slot representing white. |
| `groups` | Array of objects with a unique nonempty string `id`, a nonnegative `white_td_mm`, and a `samples` array. Each group represents a white spool. |

Each sample has a nonempty string `sample_id` unique within its group, a
`partner_slot`, a `white_fraction` strictly between 0 and 1, and three
sRGB-encoded `camera_rgb` values on a 0–255 scale. Include at least three
distinct partner slots per group. Supply the pure endpoint colors in the
palette.

Convert source colors with a different ICC profile to sRGB before using them
in the benchmark. For photo white normalization, decode the sRGB channels
to linear light, apply the normalization, then re-encode to sRGB and scale
to 0–255 for `camera_rgb`. The benchmark compares these encoded values
directly with its encoded predictions. Document the source color profile
and white-normalization procedure, and retain the original photo samples
and clipping counts.

The report includes the best grid factor for each group, its sampled
fraction range, and any fits at the grid boundary. For each partner, the tool
fits the factor with that partner's rows removed, then scores the excluded
rows. The pooled error weights every sample and encoded RGB channel equally.
The report highlights the fold for the black partner in `without_black`.
Check that slot 4 contains the actual black filament, or pass `--black-slot`
with the correct slot. To get this fold, include samples for that slot and
at least two other partner slots for training. `without_black` is `null`
when the group has no samples for the selected slot, the slot exceeds the
palette size, or the slot identifies white. The report includes SHA-256
hashes of the input and script to identify the exact run.

A replacement spool can change material properties alongside TD. Repeated
photos of one print measure imaging variation and share the same material
sample. If the photos informed the model choice, confirm the result on new
prints. Record regressions and boundary fits, and freeze the factor, endpoint
colors, reference predictions, and scoring procedure before testing new
recipes. White fractions outside the sampled range and mixtures with three
or more filaments require separate validation.
