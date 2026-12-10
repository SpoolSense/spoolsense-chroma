# TD and printed response prediction

The workbench defaults to **Color only**. **TD experimental** adds an optical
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
