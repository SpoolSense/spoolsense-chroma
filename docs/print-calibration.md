# Printed recipe calibration

Chroma can use measured D65/2° Lab values for exact filament recipes. This is
separate from [TD1S device calibration](td1s-calibration.md): a reading of raw
filament does not measure the appearance of a printed blend.

## Build a profile

1. Choose the physical palette, solve the model and download numbered test
   swatches. Extract `color-key.json` from the ZIP and retain it with the print.
2. Print the assigned recipes with the actual spools, nozzle and process. Measure
   upright faces with a suitable instrument that reports D65/2° Lab. Include
   plain-slot controls as well as blends. Do not enter preview RGB values as
   measured Lab.
3. Open **Advanced → Print calibration** and import the color key. Record a profile name,
   instrument, printer/process, nozzle diameter, layer height, slicer and physical
   spool labels in slot order. These are declarations about the physical print;
   they do not configure the exported project's presets.
4. Enter measured Lab for each numbered tile and identify its print run. Mark
   samples used for predictions as **lookup**. Print independent validation
   samples in a different run and mark those **holdout**. A run cannot serve
   both purposes. Repeat a measured recipe in the holdout run to assess the
   repeatability of that recipe's lookup prediction.
5. Build the profile and inspect the numerical report. Confirm that the loaded
   spools and print settings match before activating it. Download its JSON to
   keep it; activation lasts for the current page session. A saved profile can
   be imported again.

The UI clears an active profile when the palette or slicer changes. The API
also rejects mismatched ordered filament data or print context. Recipe JSON and
calibrated swatch keys retain the profile and declared context. Profile processing
does not add measurements to a shared server catalogue.

## What changes in the prediction

For an exact recipe, Chroma averages its lookup Lab measurements and uses that
value during recipe selection, manual overrides and preview. Measured recipes
can be considered even when their ratios fall between the ordinary search grid
steps. Unmeasured recipes still use the experimental Yule–Nielsen model.
Holdout samples never become prediction inputs. There is no interpolation or
claim that a few measurements calibrate every possible blend.

The evaluation compares baseline and lookup median ΔE2000 on the same covered
holdout samples. It reports uncovered samples separately. No coverage means no
measured-lookup validation result. These statistics assess the supplied samples;
they do not establish accuracy for other spools, settings or instruments.

Before printing any calibrated export, set the slicer to the recorded physical
conditions. Bambu exports start with P3C, 0.4 mm and 0.20 mm Standard presets;
Orca uses the recipient's printer profile. Neither is configured by the profile's
declared nozzle or process fields. The exported key repeats this reminder.

## API

`POST /api/calibration/build` accepts a swatch `key`, `name`, `context`,
`instrument` and `observations`. Each observation supplies `tile_number`, `lab`,
`print_run` and `role` (`lookup` or `holdout`).
`POST /api/calibration/inspect` accepts a complete profile. Both return the
normalized `profile` and `evaluation`. Solve/export requests carry that profile
as `calibration` and matching current conditions as `print_context`.

Profiles allow up to 256 samples. Import JSON is limited to 256 KiB. The
software workflow is covered with synthetic measurements; physical validation
on the intended printer remains outstanding.
