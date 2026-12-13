# TD and printed response prediction

**TD1S sidewall estimate (preview)** uses the selected device hex and TD with a
shared prediction rule. It needs no printed response profile or personal test
print campaign. Read [the model and evidence notes](scanner-sidewall-prediction.md)
before comparing it with the other modes. **Automatic** selects it for a complete
palette of paired original TD1S readings; it does not select it for manually
edited, simulated, or host-corrected readings.

Palettes without those paired readings use **Color only** in Automatic mode.
The separate **TD experimental** option adds an optical
sensitivity model to recipe selection. It has not been validated against printed
sidewalls across different materials and print settings. A lower predicted color difference does not establish a
better print, and repeatable scanner readings do not establish color accuracy.

**Printed response** is a separate, optional model. It uses photo-derived
endpoints and fitted optical factors for particular spools and print conditions.
It does not derive those factors from TD or calibrate the scanner.

## Use a printed response profile

1. Open **Printed response** beside the prediction controls and import a profile
   JSON. Importing only checks and displays it; it does not activate it.
2. Review the evidence, ordered spool labels, printer, process, nozzle, layer
   height and slicer. The profile applies only to that physical setup.
3. If the recorded filament values differ, **Load recorded filament palette**
   explicitly replaces the workbench palette. It does not change the measurement
   ledger or Spoolman. Only do this when those are the spools being used.
4. Confirm the physical spools and settings, then activate the profile. Activation
   selects its slicer and replaces an active measured print calibration in the
   browser. Review the resulting recipes before exporting.

Changing the palette, changing slicer or selecting another prediction mode clears
the active response profile. Reloading the page requires fresh activation.
The extra-color advisor is unavailable in this mode. Download the profile to
retain it separately; Recipe JSON and converted 3MF prediction metadata also
include it, its print context and the original filament inputs.

`spool-response-n3-v1` stores one printed color estimate and positive optical
factor per slot. The n=3 model uses normalized optical weights proportional to
`physical_fraction * optical_factor`. The physical percentages sent to the
slicer remain the recipe percentages. Pure recipes use the profile's printed
endpoint. Neither the raw scanner hex nor its TD is overwritten.

The comparison shown under a recipe is the **same recipe, raw palette**, using
the ordinary color-only model. It changes both the endpoint source and optical
weighting, so it cannot isolate the effect of either alone. Predicted Delta E is
still a model estimate, not a measurement of the printed object.

The profile format records `schema_version: 1`, `model: "spool-response-n3-v1"`,
`provenance: "camera-estimate"`, a name and evidence description, `context`, the
ordered source `filaments`, and a `response` array of `hex` and `optical_factor`.
Each context has one physical spool label per slot. The API rejects a profile
when the supplied palette or print context differs, apart from display names.
It cannot detect a physical spool or slicer-setting change outside Chroma.

Photo-derived response is distinct from a print calibration containing measured
Lab. The API can combine an applicable measured lookup with this predictor;
an exact measured recipe still takes precedence. The browser activates these
profiles separately to keep the selected evidence clear.

A factor that improves one spool's mixtures does not establish a universal
relationship between TD and sidewall color. Check new ratios and combined
factors on separate prints before relying on them. Keep camera observations,
sampling locations, controls and predictions saved before printing.

## Try a comparison

1. Set each physical filament's color and optional transmission distance (TD).
   An empty TD means unknown; zero means the opaque limit.
2. Select **TD experimental** in the recipe controls. The trial defaults are an
   effective optical path of 0.2 mm and a cross-band fraction of 0.5.
   These are assumptions, not measurements or slicer settings. They do not set
   the layer height, nozzle size or wall thickness.
3. Each recipe shows its prediction method and the color-only estimate for that
   **same recipe**. To compare separately optimized recipes, switch methods and
   export Recipe JSON for each result.

After a scanner capture, **Use from this measurement** can apply color and TD,
or TD alone. Either choice saves the full approved reading in the local ledger.
TD alone keeps the editor's existing color. Select **Use filament** to apply the
editor values to the palette. Manually editing color keeps TD; it does not make
that color a measured reference.

A mixture with any active unknown TD falls back to color-only prediction and is
labelled accordingly. Exact measured print-profile recipes take precedence over
either model. The extra-color advisor currently requires color-only mode.

Recipe JSON, swatch keys and converted 3MF metadata retain the model version,
assumptions, physical recipes and prediction provenance. A slicer may discard
custom metadata when saving, so retain the original export or Recipe JSON.

## Model and limits

`td-neighbor-v1` assumes exponential attenuation with 5% transmission at the
reported TD. This approximates the [HueForge TD definition](https://hueforge.wiki/index.php/Common_Terms#Transmission_Distance_(TD));
it does not reproduce HueForge's rendering or infer a spectrum from TD.

For effective path `d`, each filament has `T[i] = exp(log(0.05) * d / TD[i])`.
Zero TD gives zero transmission. Physical fractions `w` produce a mean
transmission `mean_T = sum(w[i] * T[i])`. An assumed cross-band fraction `g`
then gives optical weights:

```text
optical_w[i] = w[i] * (1 + g * (mean_T - T[i]))
```

These weights remain nonnegative and sum to one. They enter the existing
cube-root linear RGB mixture. The exported physical filament fractions are
unchanged. Pure filaments stay unchanged; equal TDs or `g = 0` recover the
color-only model. More opaque filaments can contribute more to the prediction.

This assumes an independent neighboring-band encounter. It does not model the
actual band order, sublayer schedule, scattering, surface reflections, spectral
absorption or backing. It cannot correct inaccurate base colors. In particular,
it does not establish a solution for the observed CMY gray or dark sidewalls.

Numerical and API tests check bounds, fallback behavior, slot identity, lookup
precedence and export consistency. Optical accuracy still needs independent
printed sidewall measurements and held-out recipes. [Issue #36](https://github.com/SpoolSense/spoolsense-chroma/issues/36)
tracks that evaluation; the experimental option is not its completion.

## Compare printed sidewalls during development

`tools/benchmark_sidewalls.py` compares fixed models against camera estimates
from development plates A, B and C. It does not update the workbench, import a
calibration profile or replace saved scanner readings. Plate D is reserved for
validation and is rejected by this development tool.

```sh
uv run --no-sync python tools/benchmark_sidewalls.py sidewall-samples.json \
  --output sidewall-comparison.json --white-slot 5 --black-slot 4
```

The input has `schema_version: 1` and a `views` array. Each view supplies:

- `id` and `plate` (`A`, `B` or `C`).
- `filaments`: the ordered physical palette, with `slot` (one-based), `hex`
  and `td_mm`. Use `null` for unknown TD.
- `samples`: `sample_id`, `physical_slots`, `ratios` and `camera_hex` for each
  photographed side face. Include one pure-filament control per slot in every
  view. Pure controls supply input colors and are excluded from mixture scores.

Views of the same plate must use the same sample IDs, recipes and scanner
palette. Set the top-level `statistic` to describe the sampling method, and keep
each photo's SHA-256 in its view's `source_sha256`. The CLI also records a hash
of the input JSON so separate mean and median runs can be traced.

Convert the photograph's color profile to sRGB before sampling. Select vertical
faces, avoid tops, edges and glare, and retain the sampling locations. Compare
linear-light pixel averages with median samples separately: visible bands can
make a median follow the dominant band rather than the whole face. Keep the
photos and their sampling records locally with the print settings and recipe key.

The report compares scanner inputs with pure-print colors from the same photo.
Each is evaluated with the existing n=3 model, the TD experiment and fixed
color-only sensitivity controls. Raw camera values and a linear-light white
normalization are reported separately, including normalization clipping.
Black-containing mixtures are reported separately because one dark, opaque
spool can make a darkening adjustment appear to validate TD. The n=4 and
lightness-based controls are exploratory comparisons chosen after inspecting
development results; they are not independently validated models.

The error metric is camera RGB discrepancy, not measured print accuracy or
Delta E. Lighting, camera processing and the shared photo used for the input
colors can favor a model. Multiple views of one plate are repeated observations,
not independent prints. Aggregate scores give each plate equal weight and
average its views first.

Freeze candidate settings before comparing against a separate validation print.
New recipes on the same spools test recipe prediction; additional spools that
separate color from opacity are needed to test whether a TD rule generalizes.
Camera-derived color estimates must stay distinct from independently measured
Lab in a print calibration profile.

## Compare a replacement white spool

A white filament can have the same reported RGB as another white and behave
quite differently in a printed mixture. A change of spool also changes material
properties other than TD. One replacement experiment cannot isolate a general
TD-to-color relationship.

`tools/benchmark_white_response.py` tests a separate, empirical explanation:
reduce or increase one white spool's optical contribution in the n=3 blend.
For physical white fraction `f` and a positive fitted factor `q`, the binary
mixture uses optical white weight `f*q / (f*q + 1-f)`. Physical filament
percentages remain unchanged. This factor is specific to the sampled spool and
print conditions; it is not a device calibration or a correction to its TD.

```sh
uv run --no-sync python tools/benchmark_white_response.py white-response.json \
  --output white-response-report.json
```

The input uses `schema_version: 1`, a one-based `white_slot`, a `palette` of
`slot` and `hex` entries, and a `groups` array. Each group has an `id`,
`white_td_mm` (metadata only), and binary-mixture `samples`. Each sample supplies
`sample_id`, `partner_slot`, `white_fraction`, and three `camera_rgb` channel
values on a 0–255 scale. Prepare these camera estimates with a documented color
profile and white-normalization procedure. Include at least three distinct
partner filaments per group. Keep the original image samples and clipping
counts; normalized RGB alone cannot recover the original camera observations.

The tool fits one shared factor for each group. It also leaves out every sample
of one partner filament at a time, fits the others, and scores that excluded
partner. An additional comparison excludes black where enough partners remain.
This tests whether a dark black sample alone drives the factor. TD is retained
as context and does not enter the calculation. A better fit therefore does not
validate TD prediction.

These are development diagnostics. Repeated photographs of a print are not
independent material tests, and selecting the model after seeing the photos
limits the meaning of the held-out-partner scores. Report boundary fits and
regressions. Freeze the factor, endpoint colors, comparator predictions and
scoring procedure before printing new recipes. Different white fractions and
three-filament mixtures are extrapolations until tested. Do not silently turn a
camera-based factor into a measured Lab profile or a default workbench model.
