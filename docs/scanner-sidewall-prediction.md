# TD1S sidewall prediction preview

The intended workflow is to measure a spool's color and transmission distance,
load a multicolor model, and calculate physical filament recipes. Users do not
need to photograph prints, fit a personal response profile, or own another color
meter to use this model.

Leave **Prediction method** on **Automatic**. Each
palette slot must contain the TD1S device-reported color and TD. Saving TD alone
while retaining a catalogue color does not provide the required inputs. The
model uses the selected hex, even if independent measured Lab is also present.
It leaves the measurement ledger, palette colors, and TD readings unchanged.
Load an earlier scan with **Saved measurements**, or save color and TD
from a live capture, then select **Use filament**. Once every slot contains an
original TD1S pair, Automatic selects the sidewall model. Editing a value returns
Automatic to color-only. Simulated or host-corrected readings are not selected
automatically. An explicit prediction choice remains selected across edits.

The model is also available explicitly under **Advanced → Prediction method**
as **TD1S sidewall estimate (preview)**. Advanced also contains manual recipe
edits, single-filament alternatives, response profiles and experimental controls.
Closing Advanced hides the controls without clearing their settings. A notice
remains visible when custom settings or recipe overrides are active.
It is a shared experimental rule, not a demonstrated
universal conversion from sensor readings to printed surface color.

## What the prints contributed

Development evidence includes the original scanner readings, printed recipe
keys, saved slicer files, sidewall photographs from multiple angles, the paired
white replacement experiment, and later position-swapped photographs. These
records serve different purposes:

- Scanner color and TD are the inputs available to the predictor at runtime.
- Sliced files check whether the requested percentages became the expected
  sublayer pattern. A correct optical forecast cannot repair a different recipe.
- Sidewall photos supply approximate development outcomes. They do not replace
  a user's scanner colors during prediction.
- Repeated views and swapped positions expose lighting and shadow sensitivity.
  They are repeated observations of one print, not independent material tests.
- The two physical whites remain distinct spools. A replacement spool does not
  inherit the earlier spool's measurements or response.

The A–E comparison contains 106 distinct mixed recipes, seven physical spools,
and 13 photo views. Four repeated mixtures across A–C reduce 78 mixed tile IDs
to 74 physical recipes. Repeated recipes are grouped before splitting training
and comparison sets. Pure controls are excluded from mixture fitting.

The fixed preview rule was fitted using only A–C photo outcomes, including when
the same recipe appears in later plates. It was then compared with new recipes
on D and E. No per-slot photographed color or per-spool factor is loaded by this
model. The separately available **Printed response** mode still uses those
spool-specific estimates and must not be confused with this preview.

## Fixed rule: `td1s-layer-v1`

1. Convert the selected scanner hex to HSV. Preserve hue. Set saturation to
   `min(S^0.25, 3*S)` and value to `min(V^0.5, 3*V)`.
2. Convert the inferred color to Lab for the existing Prusa layer model: n=3
   Yule–Nielsen mixing followed by its fitted lightness, chroma and hue
   corrections. The threefold gain cap bounds behavior near neutral and dark
   inputs; it is an engineering limit, not a measured physical constant.
3. Estimate transmission as `T = exp(log(0.05) * 0.2 / TD)`. Zero TD is opaque.
   The 0.2 mm path is a fixed trial assumption, not the slicer layer height.
4. For physical recipe weights `w`, calculate `mean_T = sum(w*T)` and optical
   weights `w * (1 + 0.5 * (mean_T - T))`. These weights affect only the forecast.
5. Export the original physical recipe percentages. Record the model version,
   selected inputs, prediction source, and same-recipe scanner-hex comparison.

If any participating slot has unknown TD, the entire recipe uses the original
n=3 model with the untransformed scanner hex colors. The result is labeled
**Scanner hex only: missing TD**. A missing TD on a zero-share slot has no effect.
The same-recipe **Scanner hex only** comparison also uses these hex colors.
Both differ from selecting ordinary **Color only**, which honors separately
measured Lab when present. The API identifies the comparison basis as
`scanner-hex`; other prediction modes report `palette`.
An explicitly supplied exact measured-recipe lookup still takes precedence.

These coefficients are shared across all slots. There is no branch based on
brand, spool name, color name, or catalogue ID. The hue-preserving rule cannot
correct arbitrary hue errors in scanner readings.

## What the comparison establishes

The following values are errors against white-normalized camera estimates on
new physical recipes, in encoded RGB channel units from 0 to 255. Lower is
better. They are not instrument measurements, print Delta E, or percentages
of color accuracy.

| Comparison | D: 25 new recipes | E: 8 new recipes |
| --- | ---: | ---: |
| Original color-only n=3 | 53.72 | 53.02 |
| Best color-only candidate fitted on A–C | 37.79 | 42.61 |
| Earlier n=6 scanner candidate with TD | 36.05 | 36.33 |
| Earlier n=6 candidate with TD disabled | 42.49 | 51.23 |
| Current layer model with TD | 33.26 | 31.04 |
| Current layer model with TD disabled | 36.68 | 39.07 |

The n=6 rows describe the earlier `td1s-sidewall-v1` candidate. A further
comparison used the existing Prusa layer model and the same scanner transform,
selecting the TD fraction from A–C only. The current `td1s-layer-v1` reduced the
camera errors to **33.26 on D and 31.04 on E**. Its matched TD-disabled control
scored 36.68 and 39.07. The Prusa family also improved the aggregate held-spool
checks over the earlier model. These results support including TD as an empirical
adjustment; they do not establish a physical account of light transport.

“New” means absent from A–C, not necessarily absent from every earlier plate.
E has seven mixtures absent from all of A–D. The comparison suggests that both
the shared color mapping and TD weighting contribute; it does not prove the
assumed optical mechanism.

Ranking existing photographed alternatives with the earlier n=6 candidate gave
mixed results. For green, the
fixed preview ties the original baseline on D and improves on E. For red, it
regresses on D and improves on E. On E it ties the fitted color-only comparator
for both targets. These rankings include pure controls and previously seen
recipes photographed on the later plates. They are not a test of every possible
recipe or of the full model geometry.

The pure-yellow comparison remains a known miss: the current model still
underestimates the orange shift caused by adding red. The existing A14 pure and
A25 90% yellow / 10% red prints demonstrate this without another test print.
Extra shared color matrices, strength factors and an optical hybrid did not
improve the overall comparisons consistently enough to adopt. A lower predicted
Delta E alone is not evidence that the mixture beats a single filament. Advanced
offers the closest predicted single-filament option and a direct way to use it.
No rule is hard-coded to SUNLU, a named color, or a physical slot.

The study used a narrow set of spools and a fixed printing process. Camera
exposure, shadows, white-reference placement, and clipping affect these scores.
The fitting grid reaches boundaries, and the model family was chosen after
examining the study. Treat these as retrospective development checks. The
existing successful green/red prints remain useful physical evidence, but were
generated by the earlier printed-response profile, not this new scanner model.

## Repeating the development benchmark

The development benchmark is maintained in the separate
[`work/td1s-sidewall-integration` checkout](https://github.com/SpoolSense/spoolsense-chroma/tree/740fc5dda8cfba6a595f7ce719939a84c3601c9f).
It is not included in this model-only branch. Before running the command below,
use a separate clone of that checkout, including its `tools/` directory and
dependencies:

```sh
git clone --branch work/td1s-sidewall-integration https://github.com/SpoolSense/spoolsense-chroma.git chroma-benchmark
cd chroma-benchmark
git checkout 740fc5dda8cfba6a595f7ce719939a84c3601c9f
uv sync --locked --python 3.12 --extra scanner
```

`tools/benchmark_scanner_predictor.py` reads the A–C camera observation format
used by the sidewall benchmark. It compares shared HSV, mixing-exponent and TD
candidates using grouped recipe folds and held-spool folds. The report includes
a separately fitted color-only comparator, the same transform with TD disabled,
baseline forecasts, boundary selections, and input hashes.

```sh
uv run --no-sync python -m tools.benchmark_scanner_predictor camera-means.json \
  --output scanner-predictor-benchmark.json
```

Local A–E evidence, source hashes, and the separate cross-plate comparison are
retained under `data/scanner-predictor-recovery-20261210/`. That local study data
is not distributed with the application. Running the predictor needs only the
installed package and the user's scanner inputs.
