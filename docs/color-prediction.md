# Color prediction

The workbench defaults to **Automatic**. A palette of paired original TD1S color
and TD readings uses the [shared scanner sidewall model](scanner-sidewall-prediction.md).
Other palettes use color-only prediction. Selecting a method explicitly keeps
that choice when the palette changes. The HTTP API defaults to color-only unless
the request selects another model.

An optional [printed response profile](td-prediction.md#use-a-printed-response-profile)
uses separate photo-derived colors and optical factors for recorded spools and
print settings. It keeps the original filament readings intact and requires
confirmation before activation. Its estimates are specific to that setup.

Color-only prediction uses a Yule–Nielsen model with exponent 3 to estimate the
color of a sidewall printed with thin, alternating filament layers. The model
converts each base swatch to linear-light sRGB, averages the cube roots of its
channels using the recipe proportions, then cubes the averages and converts the
result to D65/2° Lab. The solver ranks predicted colors by CIEDE2000 distance
to the target. Hex is a display representation of the predicted Lab.

In color-only mode, measured base Lab values take precedence over catalogue hex. A pure recipe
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
`NaiveLabMixingModel` as its Python API default, and accepts other models
through `model=`. [Prusa model methodology](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/docs/methodology.md)

For comparison with slicer color previews, pass `model=RahbMixingModel()`
to `solve_recipes`. Import the class from `spoolsense_chroma.rahb_mixing`.
It evaluates Justin Hayes's degree-four RGB polynomial using the 330 terms
in Bambu Studio 2.9.2.62 and OrcaSlicer 2.5.3. Both releases use the same
model header, Git blob `89b299471b965b144a1d38c0296c9a491280acc4`. The
upstream training target was Mixbox's pigment prediction. [Bambu model header](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/src/libslic3r/FilamentMixerModel.hpp),
[Orca model header](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/libslic3r/FilamentMixerModel.hpp),
[FilamentMixer benchmark](https://github.com/justinh-rahb/filament-mixer#comparison-to-alternatives)

A recipe with a single active slot keeps its original Lab. For two or more
active slots, Chroma converts each Lab swatch to clipped, rounded 8-bit sRGB.
It folds the slots in supplied order using each new color's share of the
accumulated weight. Each polynomial step uses a single-precision blend
fraction, evaluates in double precision, clamps and truncates to RGB bytes.
Three-way results can change with component order. Orca checks a bundled
measured-color lookup before calling this polynomial, so recipes with lookup
hits may show a different preview. [Orca blend selection and order](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/libslic3r/FilamentMixer.cpp)

## Comparison against published measurements

Each row reports median ΔE00 at the published recipe proportions. Lower is
closer to the measured color. The Prusa held-out comparison uses measured
component Lab. Bambu's table supplies component hex and measured output Lab.
The comparison includes two- and three-filament recipes and excludes Bambu's
interpolated rows. [Prusa holdout swatches](https://github.com/prusa3d/prusa-fdm-mixer/blob/79565bb00733498db11f45bd13dc9a1e70685df8/data/holdout-set.jsonl),
[Bambu Studio 2.9.2.62 recipe measurements](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/resources/filament_mixing/standard_color_recipes.json)

| Measured blends | Recipes | Lab average | Yule–Nielsen | With Prusa corrections | Rahb polynomial |
|---|---:|---:|---:|---:|---:|
| Prusa holdout | 97 | 9.29 | 8.74 | 7.92 | 8.49 |
| Bambu, all measured palettes | 776 | 17.07 | 12.65 | 11.07 | 11.74 |
| Bambu PLA Basic CMYW | 239 | 16.11 | 10.96 | 10.06 | 10.62 |
| Bambu PLA Palette CMYKW | 290 | 11.87 | 10.64 | 13.00 | 11.73 |
| Bambu PLA Basic RYBW | 247 | 23.83 | 16.49 | 10.68 | 16.26 |

A second check tested recipe selection on the web app's 10% grid. Within each
Bambu palette, targets were measured recipes off the grid and candidates were
measured two- and three-filament recipes on the grid. Each model ranked the
candidates by predicted ΔE00, breaking ties in file order. The reported median
compares the chosen candidate's measured Lab with the target's measured Lab.
The candidates were limited to combinations with a measured outcome, so this
is a comparison within the published samples.

| Bambu palette | Targets | Candidates | Lab average | Yule–Nielsen | With Prusa corrections | Rahb polynomial |
|---|---:|---:|---:|---:|---:|---:|
| PLA Basic CMYW | 137 | 102 | 13.2 | 4.8 | 4.5 | 6.0 |
| PLA Palette CMYKW | 160 | 130 | 7.5 | 7.4 | 10.8 | 9.6 |
| PLA Basic RYBW | 145 | 102 | 16.2 | 10.5 | 4.5 | 9.3 |

Every model used the published component order and predicted from its
components alone. This keeps Bambu's measured recipes available as independent
outcomes for this comparison. The Prusa-corrected model had the lowest
median selection error on CMYW and RYBW. Yule–Nielsen had the lowest on
CMYKW. The optional Rahb implementation supports comparisons with the
slicers' polynomial path across these palettes.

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

The packaged Rahb coefficients retain the upstream MIT notice. [Packaged
FilamentMixer notice](../src/spoolsense_chroma/rahb-filament-mixer-LICENSE.txt)
