# SpoolSense Chroma

**SpoolSense Chroma is a filament color-management and mixing workbench built for
CMYK 3D printing and expanded color palettes.** Use cyan, magenta, yellow, black
and white (CMYKW), then add red, orange or other colors to suit your prints.

Keep your filament colors and measurements in one place, arrange your palette
to match the spools loaded in your printer, and create color recipes from a
multicolor 3MF. Preview the estimated result, print a small sample, and adjust
the mix before committing to the full model.

- **Manage your filament colors:** save and reuse measured filaments, search
  catalogues by brand and material, or choose colors manually. Arrange palettes
  of 1–16 filaments in physical slot order.
- **Build and test mixes:** compare the original model with its predicted colors,
  adjust recipes, and download samples, measurement coupons or a converted 3MF
  for Bambu Studio or OrcaSlicer.
- **Measure with TD1S or Nix Mini 3 over USB:** capture filament color and
  transmission distance with TD1S, or measure printed samples and mixed-color
  coupons with Nix.
- **Connect [Spoolman](https://github.com/Donkie/Spoolman):** choose spools from
  your inventory and save approved measurements back to their spool records.
- **Connect [SpoolSense](https://spoolsense.org) and Home Assistant:** import
  Klipper slot inventory through SpoolSense middleware or Bambu AMS tray inventory
  through Home Assistant. Use a SpoolSense RFID scanner to identify spools when
  taking measurements.

Run Chroma locally on Mac, Windows, Raspberry Pi or Linux and open it in your
browser. Docker is also available; native Mac and Windows installations provide
direct USB scanner access. Scanners and inventory integrations are optional.

**[Start here: choose your setup](docs/start-here.md)**

Release candidate: **1.0.0**. Public installs and updates follow the stable `main` branch.
[Changelog](CHANGELOG.md) · [Setup guide](docs/start-here.md)

Models are processed on your Chroma host and discarded after the response.
Chroma does not slice models or send commands to a printer. Open the download in
your slicer to check the settings, slice and print.

Color prediction estimates the vertical faces of a layered multicolor print.
**Automatic** uses the shared TD1S sidewall model when every slot contains a
paired device color and TD reading. Other palettes use color-only prediction.
No personal response profile or calibration print campaign is required. Results
are estimates and can vary with the filament and print settings.
Manual recipe overrides, model choices and experimental controls are under
**Advanced**, which starts closed.
See [color prediction](docs/color-prediction.md) and
[validation status](docs/release-readiness.md).

![Chroma workbench showing linked original and estimated model views](docs/images/workbench.png)

The workbench above uses the built-in 16-color reference and example filaments.

## Install and run

**On a Mac**, use the [native installer](docs/macos.md). It includes USB scanner
support and creates a desktop launcher. The guide also explains how to update.

**On Windows**, use the [native installer](docs/windows.md) for a desktop shortcut
and direct USB access. Real TD1S and Nix Mini 3 captures have passed on Windows 11
with Proxmox USB passthrough and on macOS.

For a **Pi running Klipper**, use the dedicated Python environment and systemd
service in [Start here](docs/start-here.md#raspberry-pi-with-klipper). The service
limits Chroma to one CPU's worth of time, one conversion job and low scheduling
priority. Check resource use with the printer idle before running conversions
during a print. Physical Pi performance is still awaiting validation.

From a local checkout, run a native desktop installation with [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked --python 3.12
uv run spoolsense-chroma
```

The installers and Docker setup default to localhost. Follow the guide for SSH access or
deliberate LAN exposure. Chroma has no login; local-mode settings and integrations
are shared with anyone who can reach it. For storage, network access and resource
limits, see [deployment notes](docs/deployment.md).

For USB scanners on Mac or Windows, use the corresponding native installer. Docker on macOS and Windows
does not include USB forwarding; it can run the workbench without USB scanners.

## First conversion

Open <http://127.0.0.1:8000>. The built-in 16-color reference loads automatically.
Drag either model to orbit both views; scroll to zoom. Upload a `.3mf`, edit the
physical palette, compare the original with the predicted converted colors, and
download the converted 3MF. Replace the synthetic example palette with your
actual filaments in physical slot order before printing. Enter
measured Lab values in the filament editor to use your own measurements.
Editing the hex value clears existing Lab measurements so the newly entered
color is used. The editor identifies the active source of the prediction.

Drag the grip beside a filament to reorder the physical palette, or focus the
grip and use the arrow keys. Measurements follow the filament. Recipes update
to the new slot order; order-dependent calibration profiles are cleared.

Uploads can be up to 64 MiB. Projects with multiple plates open a plate picker. Choose the plate to preview
and convert; use **Change plate** to choose another. Exports contain only the
selected build instances. Native negative parts are retained for the slicer,
though the preview does not render their cutouts.

## Edit recipes

Use **Edit recipe** in a target's row to choose up to three physical slots and
whole-percentage shares totaling 100%. Each component in a mix needs at least
10%. For a single filament, set it to 100% and leave the other rows unused or
at 0%. Manual recipes update the preview and all exports; **Use automatic recipe**
restores the solver's choice. Editing filament values or replacing the model
clears overrides; reordering slots keeps their recipe ingredients attached.

Run the recipe planner from the terminal to get a table of targets, predicted
colors, ΔE2000 and physical slot percentages. Add `--json` for structured
output. [Settings example and options](docs/recipe-cli.md)

```sh
uv run spoolsense-chroma solve settings.json
```

## Choose a filament color

The filament editor includes a circular color wheel and brightness slider, with
a selected-color preview and hex field. Drag around the wheel for hue, toward
the center for less saturation, and use the slider for brightness. The hex field
and wheel stay synchronized. **Pick screen color** is available when the browser supports
the eyedropper, typically on localhost or HTTPS. Without it, the color selector
still works. These are screen estimates; changing the color clears measured Lab
values but keeps transmission distance. Choose **Use filament** to apply it.

## Print a small recipe test

The recipe editor previews the predicted mix while editing. Percentage arrows
move in steps of 10; shares turn red when the total is not 100%. Changes affect
the workbench only after **Apply recipe**.

**Download color samples** sits beside **Download converted 3MF** and exports
a sample of every displayed recipe. **Download sample** on a recipe row exports
that color alone. Both use the current mixes, including manual adjustments.
**Download coupon** beside the row's sample button exports the same recipe on the
fitted [Nix coupon](hardware/nix-fixture/README.md): 40 × 24 × 4 mm, upright,
three walls, 100% rectilinear infill and a 5 mm brim. Keep it upright when slicing.
The original C001 engraving stays on the top edge; the download filename identifies
the target color. Confirm physical filament mapping and use slower printing if
needed to keep the tall coupon attached to the bed.
Open the sample 3MF directly in the chosen slicer, confirm the physical filament
mapping and print settings, then print and compare the vertical faces. To tweak
a mix, open **Advanced**, choose **Edit recipe**, and download another sample.
Download the converted model when the samples look right.

Each 3MF plate holds up to 36 samples. In OrcaSlicer, the physical filaments and
distinct mixes on a plate must also fit within 32 filament slots. Sets that
need multiple plates download as a ZIP with a color key for each plate.

For a selected subset with text and JSON color keys, open **Advanced** and use
the recipe-table checkboxes and **Download test swatches**. The ZIP contains a converted, numbered 3MF and text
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

Open **Advanced → Print calibration** to import a swatch color key and enter instrument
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

Open **Settings**, select a filament database, and choose **Download catalogue**.
Then open a palette slot and expand **Choose from catalogue** to search by name, brand or material. **Open Filament Database** is the browser
default for broad product coverage. Select **filamentcolors.xyz** for its measured
swatches. Selecting a swatch fills its hex color and measured Lab when available;
catalogue hex values are never labeled as measurements. Searches use the local
cache. The browser remembers your selected database.

![Settings with Spoolman, integrations, hardware and filament catalogue](docs/images/settings.png)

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

## Check a printed coupon

Click **Take measurement** on the workbench to check a printed coupon with the
Nix selected in Settings → Hardware. Place the device against the cooled coupon's large
printed face, then click **Measure**. The result shows a color swatch, hex and
measured Lab values under D65 / 2°. **Measure again** takes another reading;
**Download measurement** keeps a JSON copy. This check does not change the
physical palette or add a local filament. The latest result stays visible when
reopening the measurement area, until the page is reloaded.

## Local filament measurements

Store approved optical readings independently of catalogue colors. The local
measurement ledger records spool/batch/shared-filament scope, measured versus
hex-derived Lab, optional TD in millimeters, source, timestamp and stability.

```sh
uv run spoolsense-chroma measurements import readings.json
uv run spoolsense-chroma measurements export --output backup.json
uv run spoolsense-chroma measurements resolve --spool local:sample-a
```

The optional TD1S capture workflow uses the same ledger. Save color and TD, then
select **Use filament** to load the reading into a slot. Previously saved readings
are available under **Choose local filament** in the filament editor.
Open **Local filaments** from the toolbar to add a measured filament or remove saved
readings. Removal asks for confirmation and removes that local label's saved history
for the selected sample type; filaments already loaded in the palette stay unchanged.
Selecting a saved filament uses its own name and color, without carrying over another
spool's brand or TD. Enter its material before selecting **Use filament**.
With paired original TD1S values in every slot, **Automatic** selects the shared
sidewall predictor, including its TD adjustment. The original readings stay
unchanged. [TD1S prediction workflow](docs/scanner-sidewall-prediction.md)
[Measurement schema and workflow](docs/measurements.md)

## Select spools from Spoolman

In local mode, open **Settings → Spoolman**, enter your server URL and any required bearer
token, then choose **Save settings**. Open a palette slot and choose **Choose from
Spoolman** to search your physical spools. You can use a spool's color or measure
that spool with a TD1S. Approval first saves the reading to Chroma's local ledger.
To send it to Spoolman, open **Settings → Integrations → Approved Spoolman measurements**,
review the target spool and explicitly save. Missing custom fields require your
consent. Chroma writes measurements on that spool without replacing its catalogue
color or editing the shared filament record.
[Spoolman setup and measurement workflow](docs/inventory.md)

**Integrations** also configures Klipper slot inventory through SpoolSense
middleware, Bambu tray inventory through Home Assistant, and an optional desk
RFID reader. Inline TD1S capture requires a mapped, verified loaded spool.
Desk capture can use a manual spool selection or a separate reader that is not
assigned a printer action. [Connections and workflows](docs/integration-plan.md)

## TD1S scanner

Install the optional USB dependencies with `uv sync --locked --extra scanner`
and start `uv run --extra scanner spoolsense-chroma`. Use **Settings → Hardware** to discover
and select a device, then **Measure filament** from a palette editor. Review the
capture and explicitly save it before applying its color. Scanned hex-derived
Lab stays labeled as derived from hex. Automatic prediction can use the paired
TD1S color and TD readings; the original measurements remain unchanged.
Connect the TD1S to the Chroma host. Docker needs optional dependencies and USB
passthrough; see [scanner setup](docs/scanner.md#docker-scanner-setup).

![Filament capture review with explicitly labeled simulated readings](docs/images/filament-measurement.png)

This screenshot uses labeled simulated readings. Real TD1S discovery and captures
have passed on macOS and Windows 11 with Proxmox USB passthrough.

After capture, **Reference check** reports repeatability and differences against
known hex/TD values. It does not adjust readings. **Settings → Hardware → Device calibration**
builds an optional software correction from independently known reference samples
and separate validation samples. Profiles stay on the Chroma host; corrected
measurements retain the original readings and applied profile. Device firmware
calibration still uses the manufacturer's tools. Catalogue colors and photograph
pixels are not calibration references.
[Calibration and reference guide](docs/td1s-calibration.md)

![Chroma software correction setup using a simulated device](docs/images/device-calibration.png)

No device yet? Run `spoolsense-chroma scanner capture --simulate`, or start the
server with `CHROMA_SCANNER_SIMULATED=1` for the browser workflow. Simulated
readings are labeled and kept separate from real spool measurements.
Public mode disables host scanner access.
See [setup and hardware test checklist](docs/scanner.md).

## Native macOS installation

The [Mac installer](docs/macos.md) installs a private Python runtime, scanner
support and a desktop launcher. It provides start, stop, update and uninstall
commands, keeps measurements in Application Support, and connects directly to
USB devices on the Mac. Docker and Homebrew are not required.

## Nix Mini 3 USB measurements

Mac and Windows installers include Nix support. Connect the Mini 3 by USB to the
computer running Chroma, and disconnect it from the phone app before scanning.
A browser on another computer cannot use its own USB scanner with that server.

1. Open **Settings → Hardware**, click **Detect Nix**, select it as the measurement
   device and click **Save hardware selection**. **Test Nix** checks the connection
   and displays a reading without changing a filament.
2. To measure one filament, print a coupon using only that filament. Open its
   palette editor and choose **Measure filament**. Place the Nix flat against the
   cooled coupon's large printed face, covering the sensor opening.
3. Review and save the measurement, then choose **Use filament** to apply it.
   Saved printed measurements stay separate from TD1S raw-filament readings.

For a mixed-color coupon, use **Take measurement**. Its result can be downloaded;
it does not replace a single filament's color. Nix measures printed surface color,
not transmission distance. Chroma uses D65/2° Lab for prediction. When comparing
with another app, select the same color reference in both.

Real USB captures have passed on macOS and Windows 11 with Proxmox passthrough.
Pi and Linux Docker USB capture are awaiting testing. Docker Desktop on Mac or
Windows does not provide scanner forwarding through the standard Chroma setup.
If discovery fails, check the USB data cable and close other scanner applications,
then detect again. Installation: [Mac](docs/macos.md) · [Windows](docs/windows.md).

## Conversion targets

Choose the slicer beside the conversion download button. Bambu Studio export
targets **P3C, 0.4 mm, 0.20 mm Standard, Generic PLA** and replaces the original
printing presets. OrcaSlicer exports a **portable published 3MF** carrying color
assignments and mixing recipes, without a printer preset. Open it in OrcaSlicer
2.5.3 with your own printer and nozzle selected and apply the published settings.
Complete portable Orca slicing validation is **awaiting testing**.
Both enable mixed color sublayers; PLA and PLA+ are accepted. Export excludes
auxiliary assets and existing G-code. Native
supported projects retain their source geometry, placements and paint topology;
portable models are assembled for placement in the target slicer. Review the
project before printing. Unknown color features are rejected instead of silently
discarded; multi-plate uploads require a plate selection before conversion. Download names preserve the uploaded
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

## Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --python 3.12 --extra scanner --extra rfid
uv run --no-sync ruff check .
uv run --no-sync pytest
```

The GitHub Actions workflow runs Python checks on Linux and Windows, a Windows
installer smoke test, and browser suites on an isolated test server. The [workbench test](tests/browser/workbench.cjs) checks palette
editing, downloads, swatch selection and a narrow viewport; its header gives
the invocation and browser prerequisites. The [device correction test](tests/browser/device-calibration.cjs)
uses an isolated database and simulated scanner to exercise profile creation,
approval and retention of original readings.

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

TD1S support uses [biqu-td1s](https://github.com/j-mak/biqu-td1s) by Jozef Mak,
licensed under MIT. Its [copyright and license notice](src/spoolsense_chroma/biqu-td1s-LICENSE.txt)
is included with Chroma. USB serial communication uses
[pySerial](https://github.com/pyserial/pyserial), licensed under
[BSD-3-Clause](src/spoolsense_chroma/pyserial-LICENSE.txt).
These dependencies are installed with the optional scanner support and retain
their own license notices.

Layer prediction is adapted from [Prusa's FDM mixer](https://github.com/prusa3d/prusa-fdm-mixer),
with its [MIT notice](src/spoolsense_chroma/prusa-fdm-mixer-LICENSE.txt) preserved.

Filament data comes from [Open Filament Database](https://openfilamentdatabase.org)
([source](https://github.com/SimplyPrint/open-filament-database),
[MIT notice](docs/open-filament-database-LICENSE.txt)) and
[filamentcolors.xyz](https://filamentcolors.xyz)
([source](https://github.com/itsthejoker/filamentcolors.xyz)).
