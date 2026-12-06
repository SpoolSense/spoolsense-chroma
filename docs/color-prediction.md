# Color prediction

Chroma's web app uses a Yule–Nielsen model with exponent 3 to estimate the
color of a sidewall printed with thin, alternating filament layers. The model
converts each base swatch to linear-light sRGB, averages the cube roots of its
channels using the recipe proportions, then cubes the averages and converts the
result to D65/2° Lab. The solver ranks predicted colors by CIEDE2000 distance
to the target. Hex is a display representation of the predicted Lab.

Measured base Lab values take precedence over catalogue hex. A pure recipe
keeps its measured Lab exactly. For a mixed recipe, base swatches outside sRGB
are clipped during conversion to linear light. The model takes color and
proportion as inputs. Layer height, nozzle, wall orientation, gloss, filament
transmission and effect pigments can change the printed result. The estimate
applies to sidewalls where the eye blends adjacent layers. Flat top surfaces
and translucent stacks have different viewing geometries.

Prusa derived the exponent from sidewall measurements of Prusament PLA printed
on a Prusa XL. The Python API also exposes `PrusaLayerMixingModel`, which adds
Prusa's fitted lightness, chroma and cyan-hue corrections. The browser uses the
base model for arbitrary filament brands because the corrections performed
worse on Bambu's measured PLA Palette CMYKW samples. `solve_recipes` keeps
`NaiveLabMixingModel` as its Python API default, and accepts either layer model
through `model=`. [Prusa model methodology](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/docs/methodology.md)

Justin Hayes's MIT-licensed FilamentMixer implements pigment-mixing models.
Its published PolyMixer and GPMixer accuracy figures measure agreement with
Mixbox's oil-paint predictions. Chroma uses layer-based optical mixing to
estimate interleaved sidewall color. [FilamentMixer benchmark](https://github.com/justinh-rahb/filament-mixer#comparison-to-alternatives)

## Comparison against published measurements

Each row reports median ΔE00 at the published recipe proportions. Lower is
closer to the measured color. The Prusa held-out comparison uses measured
component Lab. Bambu's table supplies component hex and measured output Lab.
The comparison includes two- and three-filament recipes and excludes Bambu's
interpolated rows. [Prusa holdout swatches](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/data/holdout-set.jsonl),
[Bambu Studio 2.9.2.62 recipe measurements](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/resources/filament_mixing/standard_color_recipes.json)

| Measured blends | Recipes | Lab average | Yule–Nielsen | With Prusa corrections |
|---|---:|---:|---:|---:|
| Prusa holdout | 97 | 9.29 | 8.74 | 7.92 |
| Bambu, all measured palettes | 776 | 17.07 | 12.65 | 11.07 |
| Bambu PLA Basic CMYW | 239 | 16.11 | 10.96 | 10.06 |
| Bambu PLA Palette CMYKW | 290 | 11.87 | 10.64 | 13.00 |
| Bambu PLA Basic RYBW | 247 | 23.83 | 16.49 | 10.68 |

A second check tested recipe selection on the web app's 10% grid. Within each
Bambu palette, targets were measured recipes off the grid and candidates were
measured two- and three-filament recipes on the grid. Each model ranked the
candidates by predicted ΔE00, breaking ties in file order. The reported median
compares the chosen candidate's measured Lab with the target's measured Lab.
The candidates were limited to combinations with a measured outcome, so this
is a comparison within the published samples.

| Bambu palette | Targets | Candidates | Lab average | Yule–Nielsen | With Prusa corrections |
|---|---:|---:|---:|---:|---:|
| PLA Basic CMYW | 137 | 102 | 13.2 | 4.8 | 4.5 |
| PLA Palette CMYKW | 160 | 130 | 7.5 | 7.4 | 10.8 |
| PLA Basic RYBW | 145 | 102 | 16.2 | 10.5 | 4.5 |

The comparisons use published swatches. Accuracy on Chroma's exact Bambu P3C
and OrcaSlicer export settings is unverified. A printed swatch with the actual
spools, nozzle and process settings is the way to check a color match.

Download the two linked files from their pinned versions and run the benchmark
with the project's Python environment.

```sh
uv run python tools/benchmark_mixing.py /path/to/holdout-set.jsonl /path/to/standard_color_recipes.json
```

The optional Prusa implementation retains the upstream
MIT notice. The MIT terms are compatible with GPLv3 and require retaining that
notice when redistributing the code. [Packaged notice](../src/spoolsense_chroma/prusa-fdm-mixer-LICENSE.txt),
[Upstream license](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/LICENSE),
[GNU license compatibility](https://www.gnu.org/licenses/quick-guide-gplv3.pdf#page=4)

Chroma adapts the model to Lab inputs, keeps intermediate channels continuous
and bounds corrected lightness to the valid Lab range. [Pinned C++ source](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/cpp/prusa_fdm_mixer.cpp)
