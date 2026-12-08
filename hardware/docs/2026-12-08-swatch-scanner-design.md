# SpoolSense Chroma swatch scanner: prototype design

Status: draft for Shane's approval. Date: 2026-12-08.
Scope: first prototype only. It measures printed swatches. Transmission comes later.

## 1. Intent

SpoolSense Chroma turns multicolor 3MF models into recipes. The printer alternates
thin layers of the user's filaments, and the eye blends them into one apparent
color. Chroma's predicted colors often do not match the printed result, for two reasons:

- Filament hex values are usually catalogue guesses.
- The blend model has not been checked against physical prints.

Shane is red/green colorblind, so judging color by eye is not an option. This
project builds a low-cost USB device that measures the color of printed swatch
**sidewalls** and reports numbers Chroma can use: CIE Lab under D65 with the 2°
observer, plus the raw readings it came from.

Chroma's print calibration (`docs/print-calibration.md` on Chroma `dev`) already
asks for "measured D65/2° Lab values" of "upright faces". This device's job is to
produce those values with known, stated uncertainty.

## 2. Goals, non-goals, anti-goals

Goals:

- Measure reflected color of printed sidewalls: single-filament swatches and
  alternating-layer blend swatches.
- Repeatable sample position, controlled light, no ambient light.
- Keep every raw channel reading and every acquisition setting.
- Documented conversion from raw counts to XYZ, Lab and sRGB, with illuminant,
  observer, assumptions and uncertainty.
- Calibration through an open host tool. No HueForge or proprietary software.
- An open, versioned USB protocol (section 8).
- Compare two sensors (TI OPT4048 and ams OSRAM AS7343) on the same optics and
  choose one on measured evidence.

Non-goals (this prototype):

- Raw filament measurement. Filament color comes from a printed single-filament
  swatch instead (Shane's decision). It shows the filament as it really prints:
  gloss, layer lines and translucency.
- Light transmission and HueForge TD. Planned as a later stage (section 13).
- Top-surface measurement.
- Changes to the Chroma repository, printer settings or connected devices.
  Integration into Chroma happens later, only with Shane's explicit approval.

Anti-goals (this would be a failure even if it "works"):

- A device that shows a confident Lab number with no uncertainty attached.
- Calibrated values that overwrite or hide raw readings.
- A claim of accuracy that was only tested on the samples used to calibrate.
- Colour-only cues in the host tool (red/green pass/fail). Use words and numbers.

## 3. Constraints

- Budget: under $100 for electronics and hardware. Shane already owns a
  ColorChecker Classic Mini, so it is outside the budget.
- Soldering: simple through-hole work only. No fine-pitch surface-mount parts.
- Reference: the ColorChecker Classic Mini only. No reference instrument will be
  bought. A BIQU TD1S exists, but it is not a reference.
- Shane has a 3D printer, a soldering iron and a multimeter.
- Host: a Raspberry Pi or a desktop computer, over USB.
- The device must work without Chroma (standalone host tool).

## 4. Approaches considered

### 4.1 Device scope

| Option | Trade-off | Result |
|---|---|---|
| Two scanners (swatch + filament) | Each optimised, but double the build | Dropped |
| One head with swappable bottoms, including a filament adapter | Shared parts, but Shane found swapping "janky" | Dropped |
| **One swatch-only device** | Simplest. Filament color comes from printed swatches | **Chosen** |

### 4.2 Sensor

| Option | Trade-off | Result |
|---|---|---|
| OPT4048 only (~$11–14) | XYZ channels follow the CIE 1931 curves (TI SBOSA84 Fig. 7-1), so the conversion is simple. Reads color only under the device's own LED | Kept as a candidate |
| AS7343 only (~$22) | 11 visible channels, but they do not follow the CIE curves. Needs a trained transform. 24 chart patches are few for that | Kept as a candidate |
| **Both, swappable at the same position** | ~$20 more. Turns "which sensor?" into a measured result | **Chosen** |
| ams AS73211 (XYZ) | Breakouts found are retired (Mikroe Color 6 Click) | Dropped |

### 4.3 Transmission (future, not this prototype)

Two methods are recorded for later (section 13): a backlit tray, and black/white
backing reflectance (Kubelka–Munk). Shane chose to start with color.

## 5. Hardware architecture

### 5.1 Optical layout: 45°/0°

```
        [ sensor cartridge ]        OPT4048 or AS7343
              |
         [ baffle tube ]            limits the view to the window
   LED  \     |     /  LED          two white LEDs at 45°
         \    |    /
   ========[ 8 mm window ]========  matte black, light-tight
           ░░ sample ░░
```

- **Geometry:** illumination at 45°, viewing at 0° (normal). This keeps the
  mirror-like reflection out of the sensor, as in CIE 15 / ISO 13655 45°:0°.
- **Two LEDs, opposite each other.** On the tray the layer lines run in a fixed
  direction. Default: the LEDs sit **along** the line direction, so the ridges
  cast the least shadow. The tray allows a 90° rotation for the orientation test
  (section 11).
- **Viewing window:** 8 mm diameter. That covers about 40 layers at 0.20 mm and
  100 layers at 0.08 mm.
- **Lit area larger than the viewed area** (about 14–16 mm lit, 8 mm viewed).
  Translucent plastic spreads light sideways ("edge loss"). If the lit spot is no
  bigger than the viewed spot, translucent samples read too dark.
- **Baffle tube:** the OPT4048 sees a wide cone (angular FWHM 99–134°, SBOSA84
  §7.5). A matte black tube between the sensor and the window limits the view to
  the window. Interior surfaces are matte black. Flocking paper is optional.
- **Light-tight:** the head rests on the sample under its own weight, guided by
  the shuttle (5.4). Its flat bottom face seals against the sample and the frame
  around it. Every measurement includes a dark reading (LEDs off) to detect
  light leaks. (Designer's call, from the CAD stage.)

### 5.2 Light source

- Requirement: CRI ≥ 95 and R9 ≥ 80, 5000–6500 K. Supplied on a star board or
  module with large solder pads (no bare SMD).
- **Chosen (Shane's decision, 2026-12-08): Nichia NVSW519A, R9080 rank, sm503
  (5000 K)**, on a 20 mm copper star board. Datasheet STS-DA1-6102D guarantees
  Ra ≥ 90 and R9 ≥ 80. This is below the Ra ≥ 95 target; it was chosen because it
  is in stock on a star (Kaidomain, about $3.20 each) and runs at the planned
  100–350 mA. The only LED found that meets Ra ≥ 95 (Nichia Optisolis) is made to
  order (6–12 weeks) and limited to 100 mA. Order the R9080 rank, mounted on the
  star. Package: 3.5 × 3.5 mm, dome Ø3.1, 2.35 mm tall (modelled in the CAD).
- **Under review (2026-12-08), see [`2026-12-08-led-research.md`](2026-12-08-led-research.md):**
  the 519A has a violet gap (almost no light at 400–420 nm). The sensor maker's
  own reflection kit uses a violet-chip LED (CRI 98). The only violet-chip LED
  sold in small numbers is the **Seoul SunLike 3030 4000 K**
  (`S1S0-3030409503-0000003S-00001`, Digi-Key, $0.76). Recommendation: buy the
  SunLike and the 519A, test both with the same head (both sit on a 20 mm star),
  and let the results pick. SunLike is a bare chip: it needs a mini hot plate and
  Sn42Bi58 paste, which Shane accepted. Shane makes the final pick before buying.
- The calibration is valid only for the LEDs it was made with. A changed LED
  means a new device calibration.
- Driver: **each LED on its own GPIO pin**, so the firmware can light one side
  or both (useful for the layer-direction test). Current is **fixed in hardware**
  by a resistor or a simple constant-current stage. No PWM dimming: it can beat
  against short integration times. Through-hole parts only. The builder chooses
  the circuit. Remaining brightness drift is removed by the white reference
  (5.4), not by the driver. (Designer's call, from the builder check.)

### 5.3 Sensors and electronics

- **Microcontroller:** Adafruit QT Py RP2040 (ADA4900). It has USB-C and a
  STEMMA QT (Qwiic) socket, so the sensors connect without soldering.
- **Sensors:** SparkFun AS7343 Qwiic (SEN-23220) and Adafruit OPT4048 (ADA6335).
  The I²C addresses differ (AS7343 0x39). The builder confirms the OPT4048
  address. The Adafruit OPT4048 is chosen over SparkFun's because Adafruit
  publishes a STEP model for the fixture CAD. (Designer's call.)
- **Correction (from the SparkFun board files):** the AS7343 board **has** a white
  LED (D2, LUXEON 3014) about 3 mm from the sensor. The firmware keeps it off.
  As a safety, cut jumper **JP3 (WLED)** to disconnect it. Jumper **JP1 (LED)**
  disables the red power LED. Board facts come from the vendor CAD, see
  `hardware/cad/vendor/fetch.sh`.
- **Swappable cartridge:** each sensor board is screwed into its own printed
  cartridge. Either cartridge slides into the same port in the head, so both
  sensors see the window from the same place. A key stops the cartridge going in
  rotated.
- **Power-indicator LEDs** on the boards are disabled (trace cut), or covered,
  to stop light leaking inside the head.
- **Electronics box on the head (Shane's decision, 2026-12-08):** the QT Py
  RP2040 and the LED driver board sit in a small box (64 × 28 × 22 mm) screwed to
  the back of the head with two M3 screws. The USB cable plugs into that box, so
  route it loosely: a tight cable can tilt the head.
- **Temperature:** each measurement logs the RP2040's internal temperature. That
  reading is coarse but enough to see warm-up trends. An extra temperature
  sensor is optional and left to the builder.

### 5.4 Sample holders

(Designer's call, from the CAD stage. The first draft had a chart plate with one
hole per patch for the head. The head is about 66 × 36 mm and the patches are
about 13 mm apart, so those holes would overlap.)

- **Shuttle:** a sleeve that guides the head up and down, with two arms. Each
  arm ends in a square peg: one in front, one behind. The rear peg sits in a slot,
  so the pair fixes position and rotation (a single peg let the view spot move
  about 3 mm). The head rests on the sample by its own weight. No magnets.
- **Frames:** each sample sits in a flat frame. The frame top is the sample
  plane. The frame has one square hole and one slot per target, at target
  position + each peg offset. The user puts the peg in a hole, and the head drops onto that target.
- **Tile frame:** station T holds a 25 × 25 × 3 mm tile on a replaceable 1 mm
  backing (black by default, white for the translucency test). The tile stands
  0.2 mm proud of the frame, so the head always rests on the tile. A small key
  peg in one of two holes sets the 0° or 90° position for the layer-direction
  test; the tile's cut corner fits round it.
- **Reference station:** station W on the same frame holds a white PTFE disk
  (virgin PTFE sheet, 2–3 mm), also 0.2 mm proud. The host measures it at the
  start of a session and every N samples. Readings are divided by the white
  reading, which removes LED and sensor drift. PTFE is stable and cheap. It is a
  drift reference, not an absolute white standard.
- **Chart frame:** a pocket for the ColorChecker Classic Mini card and one peg
  hole per patch (4 rows × 6 columns). Patch pitch and card size are estimates;
  the builder measures the real chart before printing. The 8 mm window must sit
  fully inside a patch.

### 5.5 Swatch tiles

- Printed **standing up**, so the two large faces are sidewalls. Measured lying
  flat with a sidewall facing the window.
- About 25 × 25 × 3 mm, with a cut corner and an embossed number on an edge.
- Thick enough that the backing has no visible effect for opaque filaments.
  Translucent filaments are flagged by the black/white test (section 11.7).
- Measure the centre of the face, away from the seam and the first layers.
  Slicer seam position: on the tile's narrow edge.
- **This project makes its own tiles.** Chroma's current test swatches (8 × 8 mm
  towers) were built for TD-1 testing. They are too small for the 8 mm window
  and are not used. (Shane's decision.)
- A tile generator (part of stage 4) makes two kinds of tile:
  - **Single-filament tiles:** one filament, solid.
  - **Blend tiles:** alternating layers of two or more filaments, in a set
    pattern (for example 1:1, 2:1, 3:1 layers). These test blend predictions.
- Each tile gets a unique ID, embossed on an edge. The generator writes a key
  file (JSON) that maps each ID to its filaments and layer pattern. The key file
  belongs to this project. Mapping to Chroma recipes happens later, at
  integration.
- Blend layer patterns repeat many times inside the 8 mm window (about 40 layers
  at 0.2 mm), so the window sees an average, as a person would.

## 6. Data pipeline: raw counts to color

Every step keeps its inputs. Calibrated values are always labeled derived.

1. **Raw:** channel counts, gain, integration time, LED current, LED state,
   temperature, device uptime.
2. **Dark subtraction:** the LEDs-off reading is subtracted channel by channel.
   A dark reading above a threshold sets the `ambient_light` flag.
3. **Normalise:** divide by gain × integration time, so readings taken with
   different settings can be compared.
4. **White ratio:** divide by the latest PTFE white reading taken with the same
   settings. The result is a relative reflectance per channel.
5. **To XYZ (sensor-specific transform):**
   - OPT4048: a 3×3 matrix (plus optional offset), fitted to the 24 chart patches.
   - AS7343: a regularised linear map from its channels to XYZ (ridge
     regression), fitted to the same patches. Choose the regularisation strength
     by leave-one-out cross-validation. Spectral reconstruction is a later
     option, not in this prototype.
6. **Lab:** CIE 1976 L*a*b*, D65 white point, 2° observer.
7. **sRGB:** IEC 61966-2-1, for display only. Out-of-gamut values are clipped,
   and the clipping is flagged.

**Reference values:** the ColorChecker's published values are normally given
for D50 lighting. Prefer spectral reflectance data, if it can be found, so D65/2°
can be computed directly. Otherwise, convert D50 Lab to D65 with the Bradford
transform and record that this approximation was used. The chart generation
(before or after November 2014) changes the published values. Record which
generation was used. The chart is several years old. Treat its values as
approximate, ±1–2 ΔE00 (estimate, to be stated as an uncertainty term).

**Uncertainty per reading:** the standard deviation over N sub-readings, plus the
calibration's cross-validated ΔE00 (section 11.5). Report both. Never report
Lab alone.

## 7. Three calibrations, kept apart

| Layer | What it fixes | Where it lives | Made from |
|---|---|---|---|
| **Device calibration** | This sensor + LEDs + geometry → XYZ | Device flash, exportable | Dark, PTFE white, ColorChecker run |
| **Host-side correction** | Remaining per-device bias seen in use | Chroma's existing correction profiles | Reference/validation comparisons in Chroma |
| **Prediction-model calibration** | Chroma's blend predictions vs real prints | Chroma print-calibration profiles | Lookup + holdout printed recipes measured with this device |

Rules:

- The device always reports raw readings. It reports calibrated XYZ/Lab only
  when a device calibration is loaded. The response says which calibration
  (its ID and version) was used.
- One device calibration per optical arrangement: sensor cartridge, LED set and
  window geometry. The **backing is not part of the calibration**: the chart has
  no backing, and the device cannot sense which backing is fitted. The host
  declares the backing (`black`, `white`, `none`), and it is recorded with every
  reading and export. Swatches are printed solid and thick enough to stand for
  a real printed wall; the backing only matters for translucent filaments, which
  test 11.7 flags. (Designer's call, from the builder check.) Swapping the
  sensor cartridge selects the other calibration. The cartridge is identified by the sensor's I²C response, so the
  wrong calibration cannot be applied by mistake.
- Chroma's host-side correction and print calibration do not change the device
  calibration, and the device calibration does not change them.

## 8. USB protocol (v1)

Transport: USB CDC serial. Each message is one line of JSON (NDJSON), in UTF-8.
The host sends a request. The device sends exactly one response with the same
`id`. A `proto` field carries the protocol version.

Versioning: the major version changes only for breaking changes. Unknown
fields are ignored. Unknown commands return `error: "unknown_command"`.

Commands:

| Command | Purpose |
|---|---|
| `hello` | Device ID, hardware revision, firmware version, protocol version, serial number |
| `capabilities` | Attached sensor and its channels, allowed gains and integration times, LED channels (`left`, `right`), storage free |
| `get_settings` / `set_settings` | Gain, integration time, sub-reading count, which LEDs are lit. LED current is fixed in hardware; it is reported from the device's stored hardware description, not set |
| `measure` | `kind`: `sample`, `dark` or `white`; `backing` declared by the host. Returns raw readings, settings, temperature, status flags, and calibrated values if a calibration is loaded |
| `cal_status` | Loaded calibration ID, version, sensor, date and fit statistics |
| `cal_read` / `cal_write` | Read or upload a calibration (JSON document) |
| `cal_save` | Commit an uploaded calibration to flash |
| `cal_export` | Return all stored calibrations |
| `cal_reset` | Delete calibrations (asks for confirmation with a token) |

Example:

```json
{"proto":1,"id":7,"cmd":"measure","kind":"sample","backing":"black","subreads":5}
{"proto":1,"id":7,"ok":true,"sensor":"opt4048","backing":"black","settings":{"conv_time_ms":100,"range":"auto","leds":["left","right"],"led_ma_fixed":30},"raw":{"X":[...],"Y":[...],"Z":[...],"W":[...]},"dark":{"X":12,"Y":9,"Z":15,"W":20},"temp_c":31.5,"uptime_ms":823412,"flags":[],"cal":{"id":"opt4048-2026-12-20-a","xyz":[41.2,35.0,20.1],"lab_d65_2":[65.7,18.2,22.9]}}
```

Status flags: `saturated`, `low_signal`, `ambient_light`, `unstable` (sub-reading
spread above a limit), `no_calibration`, `cartridge_changed`.

A JSON Schema for every message is committed with the firmware. The host tool
validates responses against it.

## 9. Firmware

- **CircuitPython** on the RP2040 (builder's call; switch to Arduino only if a
  timing or library problem appears). Reason: readable, editable by Shane, and
  Adafruit provides drivers for both sensors. The builder checks that both
  drivers exist and are current.
- Use the second USB serial channel (`usb_cdc.data`) for the protocol, and keep
  the console for debugging.
- Calibrations are stored as JSON files on flash. Writes go through `cal_save`
  only. The builder chooses how to make the filesystem writable from code.
- On each `measure`: LEDs off → dark reading → LEDs on → wait for the LED to
  settle (time measured in the drift test) → N sub-readings → LEDs off.

## 10. Host test tool

A small Python package and command-line tool in this project:

- `discover`, `hello`, `measure`, `dark`, `white`.
- `calibrate`: a guided ColorChecker run that prompts patch by patch, fits the
  transform, reports cross-validated ΔE00 per patch, and uploads the calibration
  on confirmation.
- `validate`: measures held-out samples and reports ΔE00 and repeatability.
- `export`: a JSON/CSV file with raw readings, settings, calibration ID and Lab.
  Each row carries the tile ID, Lab, print run and role (lookup or holdout),
  plus the filaments and layer pattern from the key file. These fields can be
  mapped to Chroma's print-calibration observations later.
- Output is plain text and numbers. Colour is never the only signal.
- The package exposes a driver shaped like Chroma's `ScannerDriver` protocol
  (`discover()`, `connect()`), so integration later is a small step. That
  integration is not part of this project.

## 11. Tests (stage 5)

Numbers are per sensor. Pass limits are set from the first results and written
down **before** the comparison runs.

1. **Repeatability:** 30 readings without moving the sample. Report the SD of L*,
   a*, b* and the mean ΔE00 from the mean.
2. **Repositioning:** remove and replace the same tile (and the head on the same
   chart patch) 10 times. Report the spread.
3. **Warm-up and drift:** one reading per minute for 60 minutes from cold, with
   temperature. This gives the warm-up time and the white-reference interval N.
4. **Ambient leak:** compare readings with room lights on and off. Expect no
   difference beyond repeatability.
5. **Accuracy on the chart:** leave-one-out cross-validation over the 24 patches
   (fit on 23, predict 1). Report median and maximum ΔE00. This is the main
   accuracy number, with the chart-age caveat.
6. **Layer-direction test:** measure tiles at 0° and 90° to the LEDs. This shows
   how much the ridge direction matters.
7. **Translucency check:** measure each tile on black and on white backings. A
   difference above repeatability marks the tile translucent. Its Lab is then
   valid only with the stated backing.
8. **Held-out printed samples:** print two runs of this project's tiles
   (single-filament and blend). Use one run for lookup and the other only for
   testing (holdout). Repeat some recipes across runs to separate print variation from
   measurement variation.
9. **Sensor decision:** choose the sensor with the lower cross-validated chart
   ΔE00, unless its repeatability is clearly worse. Write down the rule before
   the comparison.
10. **Sensor and LED decision together (if both LEDs are bought):** run tests 1,
    5 and 7 for all four pairs (OPT4048 or AS7343, with SunLike 4000 K or 519A).
    The LED can change which sensor wins, so do not pick the sensor first. Apply
    the test 9 rule to the four pairs and choose the pair. Write the rule down
    first.
11. **Fluorescence check:** measure one neon (fluorescent) tile and one bright
    white tile. Compare with how they look in daylight. A clear mismatch is the
    signal to add a UV or violet LED later (not part of this prototype).

## 12. Claims against the TD1S (stage 6)

To call this device "more accurate than the TD1S", both devices must measure the
**same samples** against **independent reference values**, and this device must
show lower ΔE00 with non-overlapping uncertainty.

That is not possible within the current constraints:

- The TD1S reads filament in its slot. It cannot read the ColorChecker or a flat
  swatch.
- A printed swatch and raw filament are different samples.
- Judging Chroma predictions with this device's own readings is circular.

What can honestly be claimed: this device's accuracy on the chart, its
repeatability, and whether Chroma's holdout predictions improve when its readings
are used. A "more accurate than TD1S" claim needs one independent measurement
session, for example a spectrophotometer borrowed once from a makerspace, a
university, or a print shop, on samples both devices can read. This is recorded
as an open option. Nothing is bought.

## 13. Later stages (not this prototype)

- **Transmission, method A (backlit tray):** an LED and a diffuser under a
  printed step tile (0.2–2.0 mm). 100 % = open tray, 0 % = LEDs off. About $3
  extra.
- **Transmission, method B (backings):** reflectance over black and white
  backings at known thickness, fitted with the Kubelka–Munk model. No extra
  hardware.
- **TD research:** test whether HueForge TD can be calculated from A or B, using
  filaments with known TD and the TD1S. Do not assume they are equal.
- **Chroma integration:** a driver and calibration screens in Chroma, with
  Shane's approval.

## 14. Bill of materials (draft, verified in stage 3)

| Item | Part | Approx. price | Source checked |
|---|---|---|---|
| Microcontroller | Adafruit QT Py RP2040 (ADA4900) | ~$10 | Retailer listings, 2026-12-08 |
| Sensor A | SparkFun AS7343 Qwiic (SEN-23220) | $21.95 | SparkFun / DigiKey |
| Sensor B | Adafruit OPT4048 (ADA6335) | ~$12.50 | to verify |
| Cables | 2× STEMMA QT / Qwiic, 100 mm | ~$2 | to verify |
| LEDs | 2× Nichia 519A R9080 5000 K on 20 mm copper star (order 3–4) | ~$7–13 | Kaidomain, 2026-12-08 |
| LEDs (test, recommended) | 5× Seoul SunLike 3030 4000 K `S1S0-3030409503-0000003S-00001` + 5× 20 mm star boards for 3030 | ~$4 + ~$3 | Digi-Key, 2026-12-08 |
| SunLike tools | Mini reflow hot plate (~10 × 10 cm) + Sn42Bi58 low-temp solder paste | ~$35–50 | to verify |
| LED driver | Through-hole transistor, resistors, perfboard | ~$3 | builder |
| White reference | Virgin PTFE sheet, 2–3 mm | ~$8–10 | to verify |
| Hardware | M3/M2.5 heat-set inserts (6), M2.5/M3 machine screws (6), M2/M2.5/M3 self-tapping screws (14); list in `hardware/cad/README.md`; zip ties, black tape | ~$10–15 | to verify |
| Printed parts | Matte black filament (owned) | $0 | — |
| **Total** | | **~$70–85** (519A only); **~$115–140** with the SunLike test LEDs and tools | |

## 15. Stages, roles and "done"

Stages (from Shane's brief):

1. Research sensor and optical options. **Done** (this document, section 4).
2. Prototype architecture and limitations. **This document.** Gate: Shane approves it.
3. Bill of materials with verified part numbers, links and prices. Gate: Shane
   approves before buying anything.
4. Wiring, fixture CAD, tile generator, firmware and host tool.
5. Tests (section 11). Gate: pass limits and the sensor-decision rule are written
   down before the comparison runs.
6. Evidence against the TD1S (section 12).

Roles: the builder (Claude) delivers the BOM, the printable CAD, the tile
generator, the wiring diagram, the firmware, the host tool and step-by-step instructions. Shane buys,
prints, solders, assembles and runs the measurements. Every physical step is
written as an instruction for Shane, with a check he can do with a multimeter or
the host tool. (Designer's call, from the builder check.)

"Done" for the prototype: the device produces raw readings, Lab with stated
uncertainty, and a written sensor decision backed by tests 1–9. Proposed target:
median cross-validated chart error ≤ 3 ΔE00. If the better sensor misses it,
**one** optics iteration is allowed (baffle, window, diffuser or LED). After
that, the honest numbers are the result, whatever they are. After the sensor
decision, the losing cartridge is kept for the later transmission work, not
used in the swatch scanner. (Designer's call; Shane may change the target.)

## 16. Left to the builder

- LED driver circuit, wiring layout and connector choice (through-hole only).
- Exact head dimensions, baffle length and magnet placement.
- Firmware structure, sub-reading count and settle times (from test 3).
- Host package layout and test framework.
- Exact LED and PTFE part numbers (stage 3, prices verified before Shane buys).
- Tile generator tool and output format (for example an STL per filament for
  single tiles, and a 3MF with layer-range filament changes for blends), and the
  first set of blend patterns.

## 17. Known limitations

- **24 patches** limit the transform, especially for the AS7343, and the chart's
  gamut does not cover very saturated filament colors.
- **Matte paper vs ridged, glossy plastic:** the calibration is made on flat
  matte patches. Sidewall texture and gloss add error that the chart cannot measure.
- **LED is not D65:** the OPT4048 measures under the LED, so a sample whose look
  changes with the light (metamerism) carries extra error after conversion to D65.
- **Fluorescent filaments** (neon, brightened whites) need UV, which the LED
  lacks. Their readings will not match daylight. Flag them, do not trust them.
  A UV LED was considered and deferred (Shane, 2026-12-08): test 11 shows
  whether one is needed.
- **Old chart:** pigment aging adds an unknown offset.
- **Coarse temperature:** the RP2040's internal sensor tracks trends only.

## Sources

- TI OPT4048 datasheet, SBOSA84 (Dec 2022): https://www.ti.com/lit/pdf/SBOSA84
- SparkFun AS7343 Qwiic: https://www.sparkfun.com/sparkfun-spectral-sensor-as7343-qwiic.html
- Adafruit AS7343 guide: https://learn.adafruit.com/adafruit-as7343-14-channel-light-color-sensor-breakout?view=all
- ams AS7343 datasheet DS001046 v6-00: https://cdn.sparkfun.com/assets/e/f/3/6/c/AS7343_DS001046_6-00.pdf (could not be retrieved; channel bandwidths still to be checked)
- SparkFun OPT4048 Qwiic: https://www.sparkfun.com/catalog/product/view/id/8102
- Calibrite ColorChecker Classic Mini: https://calibrite.com/us/product/colorchecker-classic-mini/
- Chroma `dev`: `docs/print-calibration.md`, `docs/scanner.md`, `src/spoolsense_chroma/scanner.py`
