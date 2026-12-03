# SpoolSense Chroma

Convert a multicolor 3MF into a project where every color is a **mixed filament** made from a small set of physical filaments (CMYKW, plus optional extra slots), using **measured colors of any brand**.

Targets: Bambu Studio first, then OrcaSlicer. Runs as a local application or a
server-hosted demo. Uploaded models are processed by that server and discarded
after the response; no model storage or public download links are created.

Status: working color-planning demo with an embedded 3MF viewer, uploads, linked
original/predicted views, editable one-to-seven-filament palettes, recipe search
and Bambu Studio conversion downloads. Selectable, locally cached Open Filament
Database and filamentcolors.xyz catalogues provide filament colors; SQLite stores
manual measurements separately.
The mixing model is an experimental Lab average, not a calibrated print model.
See [docs/project-brief.md](docs/project-brief.md) and the GitHub issues/milestones.

## Run the demo

```sh
uv sync --locked --python 3.12
uv run spoolsense-chroma
```

Open <http://127.0.0.1:8000>. The original built-in rocket loads automatically.
Drag either model to orbit both views; scroll to zoom. Upload a `.3mf`, edit the
physical palette, compare the original with the predicted converted colors, and
download the recipe plan. The example filament colors are synthetic. Enter
measured Lab values in the filament editor to use your own measurements.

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

Brand and type filters are case-insensitive exact matches; the main search
matches words across brand, color and type. The PLA filter includes product
variants whose parent material is PLA. The December 3 snapshot had 2,258 swatches,
including 1,250 with measured Lab; counts change as the source grows. OFD imports
single-color variants with valid hex values and excludes explicitly multicolor
variants. See [database comparison](docs/catalogue-sources.md) for the choice of
default, coverage and limitations.

## Conversion target

The converted 3MF targets **P3C, 0.4 mm, 0.20 mm Standard, Generic PLA** with mixed
color sublayers enabled. PLA and PLA+ are accepted. Export replaces the original
printing presets and excludes auxiliary assets and existing G-code. Native
supported projects retain their source geometry, placements and paint topology;
portable models are assembled and centered on the plate. Review the project in
Studio before printing. Unknown color features and multiple native plates are
rejected instead of silently discarded.

Conversion requires the stock profile bundle from Bambu Studio **2.9.2.62**.
On macOS the installed app is detected. Elsewhere set `CHROMA_BAMBU_PROFILES` to
the bundle's `resources/profiles/BBL` directory. The site remains usable for
preview and recipe planning without those files; conversion is then disabled.
No slicer executable is invoked to process a web request. See
[Bambu format and validation](docs/bambu-3mf-format.md).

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
No model or palette is added to a shared database in public mode. The default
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

The test suite generates its own portable 3MF files and the built-in rocket.
Original and converted Grinch files can be checked locally but are not tracked.
Confirm redistribution rights before adding third-party models. Tests of the
reader and recipe solver do not establish printed-color accuracy.

## Credits

Filament data comes from [Open Filament Database](https://openfilamentdatabase.org)
([source](https://github.com/SimplyPrint/open-filament-database),
[MIT notice](docs/open-filament-database-LICENSE.txt)) and
[filamentcolors.xyz](https://filamentcolors.xyz)
([source](https://github.com/itsthejoker/filamentcolors.xyz)).
