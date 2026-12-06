# SpoolSense Chroma

Convert a multicolor 3MF into a project using plain or mixed filaments from up to
16 physical slots (including nine-slot palettes). Use catalogue colors or your
own measured colors, regardless of brand.

Targets: Bambu Studio and OrcaSlicer. Runs as a local application or a
server-hosted demo. Uploaded models are processed by that server and discarded
after the response; no model storage or public download links are created.

Status: working color-planning demo with an embedded 3MF viewer, uploads, linked
original/predicted views, editable one-to-16-filament palettes, recipe search
and slicer-specific conversion downloads. Selectable, locally cached Open Filament
Database and filamentcolors.xyz catalogues provide filament colors; SQLite stores
manual measurements separately.
The default prediction uses an experimental Yule–Nielsen layer model. It estimates
sidewall appearance and is not calibrated for your own filaments or printer.
See [color prediction and validation](docs/color-prediction.md) and
[release readiness](docs/release-readiness.md) for the remaining print checks.
See [docs/project-brief.md](docs/project-brief.md) and the GitHub issues/milestones.

![Chroma workbench showing linked original and estimated model views](docs/images/workbench.png)

## Run the demo

```sh
uv sync --locked --python 3.12
uv run spoolsense-chroma
```

Open <http://127.0.0.1:8000>. The built-in 16-color reference loads automatically.
Drag either model to orbit both views; scroll to zoom. Upload a `.3mf`, edit the
physical palette, compare the original with the predicted converted colors, and
download the recipe plan. The example filament colors are synthetic. Enter
measured Lab values in the filament editor to use your own measurements.
Editing the hex value clears existing Lab measurements so the newly entered
color is used. The editor identifies the active source of the prediction.

## Solve recipes from a settings file

Use **Edit recipe** in a target's row to choose up to three physical slots and
whole-percentage shares totaling 100%. Each component in a mix needs at least
10%. Manual recipes update the preview and all exports; **Use automatic recipe**
restores the solver's choice. Changing the palette or model clears overrides.

Run the recipe planner from the terminal to get a table of targets, predicted
colors, ΔE2000 and physical slot percentages. Add `--json` for structured
output. [Settings example and options](docs/recipe-cli.md)

```sh
uv run spoolsense-chroma solve settings.json
```

## Print a small recipe test

Select target colors using the checkboxes in the recipe table and choose
**Download test swatches**. The ZIP contains a converted, numbered 3MF and text
and JSON color keys. Up to 36 tiles fit in a 82 × 118 mm layout. Each tile has an
8 × 8 × 6 mm upright tower on a 1.2 mm base; raised numbers use the same recipe.
Open the included 3MF directly in the selected slicer and review mapping and
placement. Its recipes are already assigned; do not convert it again.

Judge the vertical faces rather than only the top. The key records exact
physical slots and ratios so samples can be identified without distinguishing
red from green. Printed appearance still needs verification. An original
[16-color reference model](examples/color-test) is also available for testing the
upload/conversion workflow. Its fixed colors are independent of the loaded
filament brands. Gray is number 12, and black and white use exact sRGB endpoints.
See [reference design and use](docs/color-reference.md) for the research rationale
and numbered color key.

## Calibrate printed recipes

Open **Print calibration** to import a swatch color key and enter instrument
measurements of the printed tiles. Profiles use exact measured recipes with the
same spools and declared print settings; unmeasured recipes retain the general
prediction. Separate print runs provide validation data. Save the profile JSON
for reuse. [Printed calibration workflow](docs/print-calibration.md)

## Choose an extra color

**Find an extra color** ranks a bounded shortlist from the selected cached
catalogue using model surface areas. It shows numerical before/after color
errors and adds a candidate only when you select it. Both sides use the general
prediction model, so this is an estimate rather than a guarantee for your print.
[Advisor behavior and limits](docs/palette-advisor.md)

**Prefer fewer filaments** chooses recipes sharing the smallest possible set of
physical slots within your permitted extra ΔE2000 per target. Manual recipes
stay fixed. This counts occupied slots; actual tool changes and purge require
slicing. [Settings and selection rules](docs/recipe-cli.md#prefer-fewer-physical-slots)

## Download filament colors

Open any palette slot, select a database, and choose **Download catalogue**, then
search by name, brand or material. **Open Filament Database** is the browser
default for broad product coverage. Select **filamentcolors.xyz** for its measured
swatches. Selecting a swatch fills its hex color and measured Lab when available;
catalogue hex values are never labeled as measurements. Searches use the local
cache. The browser remembers your selected database.

The same workflow is available from the command line:

```sh
uv run spoolsense-chroma sync --source ofd
uv run spoolsense-chroma search cyan --brand sunlu --source ofd
uv run spoolsense-chroma sync --source filamentcolors
uv run spoolsense-chroma search blue --brand sunlu --type PLA+ --source filamentcolors
```

Sync fetches a complete snapshot per database at most once every 24 hours, using
bounded downloads and backoff (plus request spacing for paginated sources). `sync --force` explicitly
bypasses the daily cache. A failed refresh retains the previous catalogue and
waits 15 minutes before another ordinary attempt. Manual entries and overrides
are never overwritten. `--db` or `CHROMA_DB` chooses the base database path.
OFD uses a sibling file (`colors.ofd.sqlite3` for `colors.sqlite3`); manual entries
belong to the selected database. Existing filamentcolors data stays in its
original file. Omitting `--source` on the CLI or `source` on existing HTTP
endpoints retains filamentcolors compatibility.

Brand and type filters are case-insensitive exact matches. The main search
matches words across brand, color and type, and tolerates a single typo in
color-name words of four or more letters. Literal matches appear first. The PLA filter includes product
variants whose parent material is PLA. The December 3 snapshot had 2,258 swatches,
including 1,250 with measured Lab; counts change as the source grows. OFD imports
single-color variants with valid hex values and excludes explicitly multicolor
variants. See [database comparison](docs/catalogue-sources.md) for the choice of
default, coverage and limitations.

Use `spoolsense-chroma filaments add` to save a manual color or replace the color
shown for a synced swatch in local searches. [Manual filament CLI](docs/manual-filaments.md)

## Local filament measurements

Store approved optical readings independently of catalogue colors. The local
measurement ledger records spool/batch/shared-filament scope, measured versus
hex-derived Lab, optional TD in millimeters, source, timestamp and stability.

```sh
uv run spoolsense-chroma measurements import readings.json
uv run spoolsense-chroma measurements export --output backup.json
uv run spoolsense-chroma measurements resolve --spool local:sample-a
```

The optional TD1S capture workflow uses the same ledger. TD is preserved as
metadata and does not change the mixing prediction.
[Measurement schema and workflow](docs/measurements.md)

## Select spools from Spoolman

In local mode, open **Spoolman**, enter your server URL and any required bearer
token, then choose **Save settings**. Open a palette slot and choose **Choose from
Spoolman** to search your physical spools. You can use a spool's color or measure
that spool with a TD1S. Spoolman access is read-only. Approved readings are saved
to Chroma's local ledger.
[Spoolman setup and measurement workflow](docs/inventory.md)

## TD1S scanner

The Hardware dialog links the maker's calibration instructions. After capture,
**Reference check** shows repeatability and optional differences against known
HEX/TD values, with a JSON report download. These checks do not establish device
accuracy or adjust measurements. [Calibration and reference guide](docs/td1s-calibration.md)

Install the optional USB dependencies with `uv sync --locked --extra scanner`
and start `uv run --extra scanner spoolsense-chroma`. Use **Hardware** to discover
and select a device, then **Measure filament** from a palette editor. Review the
capture and explicitly save it before applying its color. Scanned hex-derived
Lab stays labeled as an estimate; TD is metadata, not a new mixing model.

No device yet? Run `spoolsense-chroma scanner capture --simulate`, or start the
server with `CHROMA_SCANNER_SIMULATED=1` for the browser workflow. Simulated
readings are labeled and kept separate from real spool measurements. Physical
TD1S compatibility remains unverified. Public mode disables host scanner access.
See [setup and hardware test checklist](docs/scanner.md).

## Conversion targets

Choose the slicer beside the conversion download button. Bambu Studio export
targets **P3C, 0.4 mm, 0.20 mm Standard, Generic PLA** and replaces the original
printing presets. OrcaSlicer exports a **portable published 3MF** carrying color
assignments and mixing recipes, without a printer preset. Open it in OrcaSlicer
2.5.3 with your own printer and nozzle selected and apply the published settings.
Both enable mixed color sublayers; PLA and PLA+ are accepted. Export excludes
auxiliary assets and existing G-code. Native
supported projects retain their source geometry, placements and paint topology;
portable models are assembled for placement in the target slicer. Review the
project before printing. Unknown color features and multiple native plates are
rejected instead of silently discarded. Download names preserve the uploaded
basename: `filename.3mf` becomes `filename-ss_chroma.3mf`.

The workbench accepts up to 16 physical filaments. Orca export supports at most
32 combined physical and mixed entries; Bambu export allows up to 64 mixed
entries. Exports that exceed these format limits explain the problem. Increasing
the palette capacity does not add a new printer preset: the Bambu target remains
P3C-specific.

The Bambu target requires the stock profile bundle from Bambu Studio **2.9.2.62**.
On macOS the installed app is detected. Elsewhere set `CHROMA_BAMBU_PROFILES` to
the bundle's `resources/profiles/BBL` directory. The site remains usable for
preview and recipe planning without those files; that target is then disabled.
No slicer executable is invoked to process a web request. See
[Bambu format and validation](docs/bambu-3mf-format.md).

The Orca target needs no printer profile bundle or slicer installation on the
server. It preserves the recipient's printer and process settings rather than
carrying the source project's presets. Select the actual nozzle and review layer
height, filament mapping and placement in Orca before slicing. See
[Orca export and validation](docs/orca-export.md).

The viewer reads core 3MF meshes, build/component placements, base materials,
color groups and supported Bambu filament paint. Large previews are simplified
while target areas use full geometry. Unsupported features produce explicit
warnings. See [preview support and limits](docs/3mf-preview.md).

## Public hosting

```sh
CHROMA_PUBLIC=1 uv run spoolsense-chroma --host 0.0.0.0 --port 8000
```

Public mode enables the same upload/preview/recipe workflow and read-only access
to synced swatches. Private manual entries and overrides are excluded, and
visitors cannot refresh or write the shared catalogue. Each visitor edits a palette in their own browser.
Spoolman and host scanner access are disabled in public mode. No model or
palette is added to a shared database. The default
local catalogue is `data/colors.sqlite3`; set `CHROMA_DB` to choose another path.
Preview uploads stay in memory; multipart conversion requests may use temporary
files, which are closed after processing. The frontend uses no external scripts
or CDN requests.

The HTTP upload limit is 25 MiB. Archive expansion, geometry, XML complexity and
target counts are also bounded. Two compute jobs per server process are allowed;
additional work receives a retryable busy response. For an Internet deployment,
place the app behind HTTPS with request-rate limits, matching upload limits,
timeouts and a process memory limit. Concurrency is configurable with
`CHROMA_COMPUTE_JOBS` and `CHROMA_UPLOAD_CONCURRENCY`. This repository does not
publish a site. For an ARM64 self-hosted setup with persistent storage and lower
concurrency, see [Raspberry Pi setup](docs/raspberry-pi.md). See also
[deployment notes](docs/deployment.md).

## Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --python 3.12
uv run ruff check .
uv run pytest
```

The GitHub Actions workflow runs lint and tests on Python 3.12.
The optional [browser smoke test](tests/browser/workbench.cjs) checks palette
editing, downloads, swatch selection and a narrow viewport; its header gives
the invocation and browser prerequisites.

## Python API

```python
from spoolsense_chroma.colors import Lab, delta_e_2000, hex_to_lab, lab_to_hex
from spoolsense_chroma.mixing import NaiveLabMixingModel
from spoolsense_chroma.storage import ColorStore, FilamentColor

target = hex_to_lab("#808080")
prediction = NaiveLabMixingModel().predict(
    [Lab(0, 0, 0), Lab(100, 0, 0)], [1, 1]
)
print(lab_to_hex(prediction), delta_e_2000(target, prediction))

with ColorStore("colors.sqlite3") as store:
    store.save_manual(FilamentColor("Example brand", "Grey", "PLA", target, "#808080"))
    print(store.entries())
```

Conversions use D65/2° Lab and encoded sRGB channels in the range 0–1. Display
conversion clips out-of-gamut channels; color differences use the original Lab.
The baseline averages Lab values and is intended for tests, not printed-color
accuracy. Relative recipe weights can be fractions, percentages or other
nonnegative amounts with a positive total.

`ColorStore.upsert_synced` stores a normalized color, raw API JSON and a UTC
fetch timestamp. `save_manual(..., source_id=...)` replaces the entire effective
record for an existing source ID; future syncs leave that override intact.
Deleting the manual entry reveals the latest source record. Manual entries
without a source ID are independent. Missing measured Lab remains `None`;
hex-derived Lab must not be represented as a measurement. Optional transmission
distance is stored with manual entries. See [API research](docs/filamentcolors-api.md)
for upstream fields and limitations.

## Reference fixtures

The test suite generates portable 3MF files, the default color reference and a
legacy rocket fixture for geometry regression tests.
Original and converted Grinch files can be checked locally but are not tracked.
Confirm redistribution rights before adding third-party models. Tests of the
reader and recipe solver do not establish printed-color accuracy.

## Credits

SpoolSense Chroma is licensed under [GPL-3.0-only](LICENSE). The original bundled
rocket and numbered test geometry use the same license. Third-party components
retain their own notices; see [third-party notices](docs/third-party-notices.md).

Layer prediction is adapted from [Prusa's FDM mixer](https://github.com/prusa3d/prusa-fdm-mixer),
with its [MIT notice](src/spoolsense_chroma/prusa-fdm-mixer-LICENSE.txt) preserved.

Filament data comes from [Open Filament Database](https://openfilamentdatabase.org)
([source](https://github.com/SimplyPrint/open-filament-database),
[MIT notice](docs/open-filament-database-LICENSE.txt)) and
[filamentcolors.xyz](https://filamentcolors.xyz)
([source](https://github.com/itsthejoker/filamentcolors.xyz)).
