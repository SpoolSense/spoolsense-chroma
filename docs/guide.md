# Full guide

Detailed instructions for models, filaments and measurements. New here? Follow
[Get started](../README.md#get-started) first.

- [How colors are predicted](#how-colors-are-predicted)
- [First conversion](#first-conversion)
- [Choose a filament color](#choose-a-filament-color)
- [Download filament colors](#download-filament-colors)
- [Edit recipes](#edit-recipes)
- [Print a small recipe test](#print-a-small-recipe-test)
- [Choose an extra color](#choose-an-extra-color)
- [Conversion targets](#conversion-targets)
- [Select spools from Spoolman](#select-spools-from-spoolman)
- [TD1S scanner](#td1s-scanner)
- [Nix Mini 3 USB measurements](#nix-mini-3-usb-measurements)
- [Check a printed coupon](#check-a-printed-coupon)
- [Local filament measurements](#local-filament-measurements)
- [Calibrate printed recipes](#calibrate-printed-recipes)

## How colors are predicted

Color prediction estimates the vertical faces of a layered multicolor print.
**Automatic** uses the shared TD1S sidewall model when every slot contains a
paired device color and TD reading. Other palettes use color-only prediction.
No personal response profile or calibration print campaign is required. Results
are estimates and can vary with the filament and print settings.
Manual recipe overrides, model choices and experimental controls are under
**Advanced**, which starts closed.
See [color prediction](color-prediction.md) and
[validation status](release-readiness.md).

## First conversion

Open <http://127.0.0.1:8000>. The built-in 16-color reference loads automatically.
Drag either model to orbit both views; scroll to zoom. Upload a `.3mf`, edit the
physical palette, compare the original with the predicted converted colors, and
download the converted 3MF. Replace the synthetic example palette with your
actual filaments in physical slot order before printing. Enter
measured Lab values in the filament editor to use your own measurements.
Editing the hex value clears existing Lab measurements so the newly entered
color is used. The editor identifies the active source of the prediction.

To remove an unused slot, open its filament and choose **Remove filament**.
Any slot can be removed, with at least one filament left in the palette.
Removing a slot does not delete its saved measurements.

Drag the grip beside a filament to reorder the physical palette, or focus the
grip and use the arrow keys. Measurements follow the filament. Recipes update
to the new slot order; order-dependent calibration profiles are cleared.

Uploads can be up to 64 MiB. Projects with multiple plates open a plate picker. Choose the plate to preview
and convert; use **Change plate** to choose another. Exports contain only the
selected build instances. Native negative parts are retained for the slicer,
though the preview does not render their cutouts.

## Choose a filament color

The filament editor includes a circular color wheel and brightness slider, with
a selected-color preview and hex field. Drag around the wheel for hue, toward
the center for less saturation, and use the slider for brightness. The hex field
and wheel stay synchronized. **Pick screen color** is available when the browser supports
the eyedropper, typically on localhost or HTTPS. Without it, the color selector
still works. These are screen estimates; changing the color clears measured Lab
values but keeps transmission distance. Choose **Use filament** to apply it.

## Download filament colors

Open a palette slot and expand **Choose from catalogue** to search by name,
brand or material. If the catalogue is empty, choose **Download catalogue** in
the picker. Progress and errors appear there; use **Retry catalogue status** if
Chroma cannot check the download. Open **Settings** to choose a different
filament database or refresh its cached entries. **Open Filament Database** is the browser
default for broad product coverage. Select **filamentcolors.xyz** for its measured
swatches. Selecting a swatch fills its hex color and measured Lab when available;
catalogue hex values are never labeled as measurements. Searches use the local
cache. The browser remembers your selected database.

![Settings with Spoolman, integrations, hardware and filament catalogue](images/settings.png)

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
variants. See [database comparison](catalogue-sources.md) for the choice of
default, coverage and limitations.

Use `spoolsense-chroma filaments add` to save a manual color or replace the color
shown for a synced swatch in local searches. [Manual filament CLI](manual-filaments.md)

## Edit recipes

Use **Edit recipe** in a target's row to choose up to three physical slots and
whole-percentage shares totaling 100%. Each component in a mix needs at least
10%. For a single filament, set it to 100% and leave the other rows unused or
at 0%. Manual recipes update the preview and all exports; **Use automatic recipe**
restores the solver's choice. Editing filament values or replacing the model
clears overrides; reordering slots keeps their recipe ingredients attached.

Run the recipe planner from the terminal to get a table of targets, predicted
colors, ΔE2000 and physical slot percentages. Add `--json` for structured
output. [Settings example and options](recipe-cli.md)

```sh
uv run spoolsense-chroma solve settings.json
```

## Print a small recipe test

The recipe editor previews the predicted mix while editing. Percentage arrows
move in steps of 10; shares turn red when the total is not 100%. Changes affect
the workbench only after **Apply recipe**.

**Download color samples** sits beside **Download converted 3MF** and exports
a sample of every displayed recipe. **Download sample** on a recipe row exports
that color alone. Both use the current mixes, including manual adjustments.
**Download coupon** beside the row's sample button exports the same recipe on the
fitted [Nix coupon](../hardware/nix-fixture/README.md): 40 × 24 × 4 mm, upright,
three walls, 100% infill and a 5 mm brim. The Bambu export uses zig-zag infill;
the Orca export uses rectilinear. Keep it upright when slicing.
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
[16-color reference model](../examples/color-test) is also available for testing the
upload/conversion workflow. Its fixed colors are independent of the loaded
filament brands. Gray is number 12, and black and white use exact sRGB endpoints.
See [reference design and use](color-reference.md) for the research rationale
and numbered color key.

## Choose an extra color

**Find an extra color** ranks a bounded shortlist from the selected cached
catalogue using model surface areas. It shows numerical before/after color
errors and adds a candidate only when you select it. Both sides use the general
prediction model, so this is an estimate rather than a guarantee for your print.
[Advisor behavior and limits](palette-advisor.md)

**Prefer fewer filaments** chooses recipes sharing the smallest possible set of
physical slots within your permitted extra ΔE2000 per target. Manual recipes
stay fixed. This counts occupied slots; actual tool changes and purge require
slicing. [Settings and selection rules](recipe-cli.md#prefer-fewer-physical-slots)

## Conversion targets

Choose the slicer beside the conversion download button. Bambu Studio export
targets **P3C, 0.4 mm, 0.20 mm Standard, Generic PLA** and replaces the original
printing presets. OrcaSlicer exports a **portable published 3MF** carrying color
assignments and mixing recipes, without a printer preset. Open it in OrcaSlicer
2.5.3 with your own printer and nozzle selected and apply the published settings.
Complete portable Orca slicing validation is **awaiting testing**.
Both enable mixed color sublayers. Chroma currently exports PLA presets and
accepts PLA/PLA+ only. This is a limitation of the current exporter; multicolor
printing itself can use PETG, ASA, ABS and other materials with suitable settings.
Export support for those materials still needs to be added. Export excludes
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
Standard macOS and Windows installations are detected. For other locations,
set `CHROMA_BAMBU_PROFILES` to
the bundle's `resources/profiles/BBL` directory. The site remains usable for
preview and recipe planning without those files; that target is then disabled.
No slicer executable is invoked to process a web request. See
[Bambu format and validation](bambu-3mf-format.md).

The Orca target needs no printer profile bundle or slicer installation on the
server. It preserves the recipient's printer and process settings rather than
carrying the source project's presets. Select the actual nozzle and review layer
height, filament mapping and placement in Orca before slicing. See
[Orca export and validation](orca-export.md).

The viewer reads core 3MF meshes, build/component placements, base materials,
color groups and supported Bambu filament paint. Large previews are simplified
while target areas use full geometry. Unsupported features produce explicit
warnings. See [preview support and limits](3mf-preview.md).

## Select spools from Spoolman

In local mode, open **Settings → Spoolman**, enter your server URL and any required bearer
token, then choose **Save settings**. Open a palette slot and choose **Choose from
Spoolman** to search your physical spools. You can use a spool's color or measure
that spool with a TD1S. Approval first saves the reading to Chroma's local ledger.
To send it to Spoolman, open **Settings → Integrations → Approved Spoolman measurements**,
review the target spool and explicitly save. Missing custom fields require your
consent. Chroma writes measurements on that spool without replacing its catalogue
color or editing the shared filament record.
[Spoolman setup and measurement workflow](inventory.md)

**Integrations** also configures Klipper slot inventory through SpoolSense
middleware, Bambu tray inventory through Home Assistant, and an optional desk
RFID reader. Inline TD1S capture requires a mapped, verified loaded spool.
Desk capture can use a manual spool selection or a separate reader that is not
assigned a printer action. [Connections and workflows](integration-plan.md)

## TD1S scanner

The Mac and Windows installers include TD1S support. On a Pi or Linux host,
select scanner support when running the installer. For a source checkout,
install it with `uv sync --locked --extra scanner` and start
`uv run --extra scanner spoolsense-chroma`. Use **Settings → Hardware** to discover
and select a device, then **Measure filament** from a palette editor. Review the
capture and explicitly save it before applying its color. Scanned hex-derived
Lab stays labeled as derived from hex. Automatic prediction can use the paired
TD1S color and TD readings; the original measurements remain unchanged.
Connect the TD1S to the Chroma host. See [scanner setup](scanner.md).

![Filament capture review with explicitly labeled simulated readings](images/filament-measurement.png)

This screenshot uses labeled simulated readings. Real TD1S discovery and captures
have passed on macOS and Windows 11 with Proxmox USB passthrough.

After capture, **Reference check** reports repeatability and differences against
known hex/TD values. It does not adjust readings. **Settings → Hardware → Device calibration**
builds an optional software correction from independently known reference samples
and separate validation samples. Profiles stay on the Chroma host; corrected
measurements retain the original readings and applied profile. Device firmware
calibration still uses the manufacturer's tools. Catalogue colors and photograph
pixels are not calibration references.
[Calibration and reference guide](td1s-calibration.md)

![Chroma software correction setup using a simulated device](images/device-calibration.png)

No device yet? Run `spoolsense-chroma scanner capture --simulate`, or start the
server with `CHROMA_SCANNER_SIMULATED=1` for the browser workflow. Simulated
readings are labeled and kept separate from real spool measurements.
Public mode disables host scanner access.
See [setup and hardware test checklist](scanner.md).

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
Raspberry Pi USB capture is awaiting testing.
If discovery fails, check the USB data cable and close other scanner applications,
then detect again. Installation: [Mac](macos.md) · [Windows](windows.md).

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
spool's brand or TD. Choose **Edit details** beside a saved filament to set its
material and optional brand once. Those details fill in automatically the next time
that filament is selected, including after a new scan with the same local spool label.
Details are shared by raw-filament and printed-sample readings for that label. Editing
them does not change measurements or filaments already in the palette. Older readings
without details still need a material entered before selecting **Use filament**.
These details are stored in Chroma's local database; measurement JSON exports contain
readings only, so use a database backup to keep the details too.
With paired original TD1S values in every slot, **Automatic** selects the shared
sidewall predictor, including its TD adjustment. The original readings stay
unchanged. [TD1S prediction workflow](scanner-sidewall-prediction.md)
[Measurement schema and workflow](measurements.md)

## Calibrate printed recipes

Open **Advanced → Print calibration** to import a swatch color key and enter instrument
measurements of the printed tiles. Profiles use exact measured recipes with the
same spools and declared print settings; unmeasured recipes retain the general
prediction. Separate print runs provide validation data. Save the profile JSON
for reuse. [Printed calibration workflow](print-calibration.md)
