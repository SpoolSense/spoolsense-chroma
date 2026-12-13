# Recipe solver CLI

Save the desired target colors and your physical filament palette in `settings.json`.
List the filaments in slot order, starting with slot 1.

```json
{
  "targets": ["#FFFFFF", "#636363", "#FF0000"],
  "filaments": [
    {"name": "Example black", "hex": "#000000"},
    {"name": "Example white", "hex": "#FFFFFF"}
  ],
  "step_percent": 5,
  "max_components": 2
}
```

```sh
spoolsense-chroma solve settings.json
spoolsense-chroma solve settings.json --json > recipes.json
```

The command uses the same input fields as `POST /api/solve`. Supply 1–256
six-digit RGB hex targets and 1–16 filaments. Each filament needs `name` and
`hex`. `manufacturer` and `material` default to `Manual` and `PLA`. You can
also supply `lab` and `lab_provenance` for a filament with Lab data. The
settings file can be up to 128 KiB.

`step_percent` accepts 5, 10, 20, 25 or 50 and defaults to 10. Mixed recipes
use at least 10% of each component. `max_components` defaults to 3 and
accepts 1–3. Set it to 1 to compare plain filaments only.

The table reports the target, predicted color, ΔE2000 and percentages by
physical slot. It flags poor matches when ΔE2000 exceeds 15. JSON includes
the mixing model, warnings, normalized filament inputs and one recipe per
target in input order. Each recipe includes its `target_hex`, `predicted_hex`,
`predicted_lab`, `delta_e`, `out_of_gamut`, `overridden`, zero-based `indices`
into the `filaments` array and fractional `ratios` between 0 and 1. Predictions
use the experimental layer-mixing model. Check matches against printed swatches
with your filaments and process settings.

## Choose a recipe manually

Add an `overrides` field to set recipes for specific target colors. For the
example palette above, this assigns 31% black and 69% white to `#636363`.

```json
{
  "overrides": {
    "#636363": {"indices": [0, 1], "ratios": [0.31, 0.69]}
  }
}
```

Use distinct zero-based slot indices and one fractional ratio per index. The
ratios must total 1 using whole percentage points. For a plain filament, use
one index with a ratio of `1`. Mixed recipes use two or three slots, with at
least 10% per slot and at most `max_components` slots. The search grid applies
to automatic recipes. Chroma recomputes the prediction and ΔE2000 for your
selected recipe and sets `overridden` to `true`.

## Prefer fewer physical slots

Add these fields to choose recipes that share physical filaments across targets.

```json
{
  "prefer_fewer_filaments": true,
  "max_extra_delta_e": 2
}
```

The preference is off by default. When enabled, Chroma chooses the smallest
set of physical slots that keeps each automatic target within its own best
ΔE2000 plus `max_extra_delta_e`. That allowance defaults to `2` and accepts
values from `0` through `5`. Manual recipes keep their selected slots and shares.

When several slot sets are equally small, Chroma chooses the one that comes
first in slot order. Each automatic target then uses its closest recipe within
that set. JSON output reports one-based `used_slots`, their `count` and the
`baseline_count` from independent best matches under `filament_usage`. Actual
tool changes and purge amounts depend on the sliced project.
