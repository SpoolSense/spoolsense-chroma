# TD1S calibration and reference checks

Use **Hardware → Device calibration** to build a software correction stored on
the Chroma host. Use HueForge or the AJAX TD1 Interface Tool for calibration
stored on the connected device itself.
Use Chroma's **Reference check** to record what that device reads from a particular
piece of filament. To check the color of a printed recipe, measure its printed
sidewall under known conditions. Each answers a different question.

## Calibrate in Chroma

1. Open **Hardware → Device calibration**, choose the device, and record its
   firmware, hardware calibration state, reference source and measurement conditions.
2. Capture at least three distinct color fit samples spanning dark to light in
   every RGB channel, or two fit samples for TD alone. Enter independently known
   reference values for those same physical samples. Photograph pixels and
   catalogue swatches do not establish a calibrated reference.
3. Reserve at least one separate sample for **Validation**, not fitting. Prefer
   several varied colors and TDs. Validation values must be within the fitted
   ranges and must not duplicate a fit observation.
4. Choose **Preview correction** and inspect the before/after errors. Saving is
   blocked if mean validation error increases for either enabled property.
   Passing this check does not establish accuracy beyond the tested references.
5. Choose **Save reviewed profile**. Export a copy with **Download profile**.
6. In **Measure filament**, select the saved Chroma device calibration and confirm
   that the device setup still matches. Review the original and corrected readings
   before approving a measurement. Selecting **None** captures device-reported values.

Profiles persist in `<catalogue database>.device-calibration.sqlite3` beside the
host's database. Back up this sidecar with the database. Profiles have immutable
content IDs; saving the same profile twice does not create another version.
The JSON export includes the references, coefficients and validation results.
There is no profile-import UI yet. A correction is never automatically selected.
Profiles are limited to 32 KiB to leave room for the original samples within a
measurement's 64 KiB provenance budget. Shorten labels or notes if a profile is
too large. After a completed capture, **Discard and change profile** clears the
unsaved capture and lets you choose another profile or use device-reported values.

The first method fits independent gain/offset corrections in linear-light sRGB
and an optional independent TD gain/offset. It does not fit cross-channel effects,
spectra or printer behavior. Color differences use hex-derived D65/2° Lab, not
directly measured Lab. TD is left untouched unless TD correction was selected.
Color gain/offset fitting is bounded to avoid output clipping within the reference
range. Readings outside any fitted range cannot be saved using that profile;
capture again without it or build a wider reference set.

Every approved corrected measurement retains device-reported samples, the
uncorrected aggregate, and the complete applied profile in `raw_data`.
Repeatability still describes the original device samples. Reference checks also
use those original readings. No corrected value is fed back through the correction.
The device may already apply its own firmware calibration; “device-reported” means
unmodified by Chroma, not unprocessed sensor output.

Profiles are bound to the discovered device identity and simulation mode. With the
current TD1S driver that identity includes the serial port, so moving ports can
require a new profile. Firmware or hardware calibration changes are not detected
automatically: build a new profile after either changes. Reference captures do not
save spool measurements or contact printers. Public sites cannot access this page's
scanner APIs. Simulated profiles are only software fixtures, not physical calibration.

The correction layer is independent of the scanner driver. Future hardware can
provide readings through the driver interface and add a new versioned correction
method if it exposes richer measurements. This does not implement a new device driver.

## Calibrate the device firmware

Connect the TD1S with a USB data cable and give the vendor tool exclusive access
to it. Close Chroma's active capture before starting. Look up the device's firmware
version and follow the instructions for that version in the tool. AJAX publishes
standalone installers for macOS and Windows. Its resources page lists Linux
support as pending. For a Raspberry Pi installation, the vendor procedure can
be done on a supported desktop before reconnecting the device to Chroma.
[AJAX tools and resources](https://ajax-3d.com/resources/)

Use the vendor's TD1/TD1s color calibration guide and supply the physical
filaments requested by its RGB procedure. Firmware matters here. AJAX's 2.0.3
release notes document a fix for an RGB offset file damaged during calibration.
When troubleshooting an empty filament path reported as blocked, AJAX's
earlier TD-1 guide describes LED recalibration with the path empty. Editing TD
or color in HueForge's add-filament dialog adjusts a library entry. Follow the
device calibration prompts for sensor adjustments.
[AJAX color calibration guide](https://ajax-3d.com/td1-td1s-color-calibration-guide/),
[maker-linked demonstration](https://www.youtube.com/watch?v=WWLqqXZ5GzU),
[AJAX firmware release notes](https://github.com/AJAX-3D-LLC/TD1iTs-version/blob/td1-firmware-v2.0.3/version.json),
[AJAX HueForge user guide](https://ajax-3d.com/td-1-hueforge-user-guide/)

## Check a reference in Chroma

1. Reserve a labeled piece from the same spool for repeated checks. Record the
   lot, reference source, firmware version and date alongside the report. An
   independent TD measurement of that piece is a stronger comparison than a
   catalogue value for the product. HueForge reports that TD can vary between
   batches and along a spool. [HueForge TD-1 notes](https://hueforge.wiki/index.php/TD-1)
2. Close the vendor tool, refresh **Hardware** in Chroma and open **Measure filament**
   for a slot. Complete a fresh capture, then open **Reference check**. You can
   try the workflow before the unit arrives by starting Chroma with
   `CHROMA_SCANNER_SIMULATED=1`. The report marks those samples as simulated.
   [Scanner setup](scanner.md)
3. Enter a reference label and any known six-digit sRGB hex or TD in millimeters.
   Either value can be omitted. With both omitted, the report describes the
   capture on its own. Choose **Check reference** and download the JSON if you
   want a record. This check reads the completed capture in memory. Saving a
   stable reading to the local ledger is a separate action.
4. For a before-and-after comparison, retain a report from each occasion. Repeat
   the insertion with the same piece and record the conditions. Repeated serial
   samples from one capture can show short-term variation. Separate insertions
   also test sample positioning.

**TD difference** is the observed median minus the reference, in millimeters.
For a 3 mm reading and a 4 mm reference, the report shows −1 mm and −25%.
A zero reference permits the signed difference in millimeters only. BIQU advertises ±7.5%
TD accuracy. Chroma reports the difference for the supplied sample without
using that specification as a pass/fail threshold.
[BIQU TD1S specifications](https://biqu.equipment/products/bigtreetech-td1s)

**Color difference** is CIEDE2000 between the observed hex and the supplied
reference hex, both converted from sRGB to D65/2° Lab. A zero result means
the digital colors match. Comparing with a manufacturer's screen swatch tests
agreement with that swatch. An instrument measurement of the physical material
is needed to assess color accuracy.

The report retains each sample's hex, TD and time. It lists the median color and
TD, sample count, largest within-channel RGB span in 8-bit units, TD range, and
the scanner's stability assessment. A stable capture can have a repeatable bias.
The report calculates differences and applies no offset to future readings.
Physical acceptance with a TD1S remains tracked in
[Chroma issue #38](https://github.com/SpoolSense/spoolsense-chroma/issues/38).

## Check the printed result

HueForge's Seashell method uses a calibration print to estimate a filament's TD.
Chroma predicts sidewall color for alternating layers. To assess those
predictions, print single-filament controls and fixed-ratio blends using the
intended nozzle, process settings and spools. Measure the upright faces in a
consistent geometry and lighting setup, and compare against the recipe
predictions. Keep these observations identified as printed samples in the
ledger. Reserve separate swatches for validation if you fit a correction.
[HueForge FAQ](https://shop.thehueforge.com/pages/hueforge-faq-1),
[Chroma printed color reference](color-reference.md),
[Chroma color prediction](color-prediction.md)
