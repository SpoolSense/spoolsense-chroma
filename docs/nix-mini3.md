# Nix Mini 3 USB

Status: experimental USB discovery, capture, approval and local measurement storage
are available under Hardware. The package includes USB initialization data. Direct USB captures have worked on
macOS without SDK activation. The release targets are native
Raspberry Pi/Linux and a Linux Docker host,
with the device attached to the Chroma host. A browser on another computer does
not provide USB access to the server.

## Verified vendor information

- Nix documents USB connectivity for its SDK and includes Mini 3 support.
- For Linux, Nix lists USB serial command documentation available by contacting
  the vendor. No public command specification was found during this research.
- The official macOS SDK 4.2.3 measurement table includes D65/2 degree Lab for
  Mini 3. It does not provide spectral measurements. The SDK requires activation.
  Its native framework is not part of Chroma or its Docker image.
- Mini 3 measures reflected surface color in M2 mode. It is not a TD instrument.
- Nix specifies a 13 mm minimum sample. The general FAQ describes a 15 mm scan
  area. The existing 8 by 6 mm printed tower faces are too small.

Sources checked December 10, 2026:
[SDK platforms](https://www.nixsensor.com/nix-software-development-kit/),
[macOS SDK](https://github.com/nixsensor/nix-universal-sdk-ios-dist/tree/278780d56597355d7fdf599a8fa9fabbdb6967c7),
[measurement data](https://nixsensor.github.io/nix-universal-sdk-ios-dist/documentation/nixuniversalsdk/handling-measurements),
[Mini 3 dimensions](https://www.nixsensor.com/color-sensor-comparison/),
[FAQ](https://www.nixsensor.com/faq/).

### SDK and community investigation

The downloaded macOS 4.2.3 framework, Windows 4.2.4 NuGet package and Android
4.2.3 AAR were inspected locally. They are development references, not Chroma
dependencies or files distributed in its image.

- The macOS SDK's public `DeviceType.fromVid(0x2AF6, pid: 0x000A)` function was
  compiled and executed. It returned `Nix Mini 3`. A different vendor ID returned
  unknown, and product ID `0x0006` returned Mini 2. This checks the SDK's mapping,
  independently of the later attached-device tests. Chroma recognizes the Mini 3 ID pair even when
  USB manufacturer and product text are missing.
- The Windows package contains DLLs and XML API documentation for Windows .NET
  and .NET Standard. The latter still declares Windows SDK dependencies, so its
  target name is not evidence of Linux support. Its serial implementation has a
  115200 baud constant. Subsequent inspection identified the Mini 3 session
  initialization and read/scan framing; a separate local direct USB experiment tested
  those commands on hardware.
- The Android AAR contains compiled classes and color lookup resources. Its
  published `sources.jar` contains only a README. Neither package includes the
  requested Linux serial command manual.
- The official example and wrapper documentation links back to vendor download
  pages. Those download URLs returned HTTP 403 during this investigation; the
  example archives themselves were not obtained.
- The community ColorMatcher implementation uses the official SDK for Windows
  USB capture and a stub for Linux/macOS. Quimresa uses Bluetooth GATT. Neither
  establishes a Linux USB implementation for Chroma.

Package sources:
[Windows 4.2.4](https://www.nuget.org/packages/NixUniversalSDK/4.2.4),
[Android 4.2.3 files](https://repo.maven.apache.org/maven2/com/nixsensor/universalsdk/4.2.3/),
[Windows examples](https://nixsensor.github.io/nix-universal-sdk-windows-doc/docs/example-apps.html),
[C/C++ wrapper](https://nixsensor.github.io/nix-universal-sdk-windows-doc/docs/wrapper.html).
Community sources:
[ColorMatcher reader](https://github.com/CRAMAR/ColorMatcher/blob/c7c2fc70a426feb752402d44117536ad443fa6d1/ColorMatcher/Models/NixMini3Reader.cs),
[Quimresa Bluetooth service](https://github.com/luisedtn/quimresaapp/blob/272c2c4efcef1a21f3fcbaa22c1ea7b20dd0f7ed/src/services/NixBluetoothService.ts).

Public repository searches for Mini 3 with `ttyACM`, `libusb`, `cdc_acm`, and
Python `serial.Serial` did not locate a USB implementation. That is a research
result, not proof that none exists. The subsequent local prototype completed
scan exchanges and comparisons with the phone app on gray, near-white and green
samples. Wider color checks and target-host validation remain.

### Lessons from the community Windows reader

The ColorMatcher reader was checked against the XML API reference in its declared
NixUniversalSDK 4.2.2 dependency. Its application sequence is useful independently
of Windows: enumerate USB devices, connect, request a measurement, inspect command
and scan status, then release the connection. The actual USB bytes remain inside
the vendor SDK; the reader does not define its own serial protocol.

For Chroma, the corresponding capture requirements are:

- Let the user select the detected Mini 3 instead of connecting to the first Nix
  device in the list. Keep USB operation independent of Bluetooth availability.
- Wait for the connected device to become idle and allow only one operation at
  a time. Distinguish busy, timeout, low power, ambient-light and license errors.
  Closing the measurement session must release the connection.
- Validate the returned M2 measurement and check that D65/2 color data is available.
  Preserve full-precision Lab and its reference rather than using the reader's
  clamped 8-bit RGB result. The SDK's color conversion helpers default to D50/2
  unless a reference is supplied explicitly.
- Record firmware and the reported calibration/temperature-compensation state
  with an approved capture. Reading those properties does not imply running
  calibration or changing device settings.
- Treat successful scan status as success, not a measured accuracy percentage.
  The example's 0/100 quality score is derived from a status byte. Repeatability
  requires separate repeated readings; accuracy requires a known reference.

The community code is not a validated driver specification. Its constructor
calls license activation with one argument, whereas the declared 4.2.2 API
documents an options string and signature. Its sensor test file exercises
`StubSensorReader`. No community application build or real-device capture was
run as part of this review.

References:
[reader source](https://github.com/CRAMAR/ColorMatcher/blob/c7c2fc70a426feb752402d44117536ad443fa6d1/ColorMatcher/Models/NixMini3Reader.cs),
[sensor tests](https://github.com/CRAMAR/ColorMatcher/blob/c7c2fc70a426feb752402d44117536ad443fa6d1/ColorMatcher.Tests/SensorReaderTests.cs),
[SDK operations](https://nixsensor.github.io/nix-universal-sdk-windows-doc/docs/device-operations.html),
[SDK measurement data](https://nixsensor.github.io/nix-universal-sdk-windows-doc/docs/handling-measurements.html).

## Native diagnostics

In a private installation, open **Hardware**, select **Nix Mini 3** as the
measurement device, then choose **Detect Nix**.
Detection runs only when that button is pressed. It reports possible Nix USB
devices, an empty result, or an actionable dependency error. Scanning is a separate
button. Closing the dialog discards unsaved
captures and ignores late discovery responses.
The corresponding read-only endpoint is `GET /api/nix/devices`; it returns no
local device paths and refuses access in public mode.

```sh
uv sync --locked --python 3.12 --extra nix
uv run --no-sync spoolsense-chroma nix devices
uv run --no-sync spoolsense-chroma nix devices --show-paths
```

Keep any other extras used by the installation when syncing. The `nix` extra
adds only pyserial and does not require the TD1S library.

Discovery reads operating-system metadata. It does not open any serial port,
send commands, or verify a device model. Results are marked `candidate` and
the CLI reports discovery only. The web API reports whether session setup is
available, which is not a successful connection test. Discovery matches the Mini 3 USB ID pair or
Nix branding in USB manufacturer/product metadata; an empty list does not prove
the device is unsupported. Some hosts omit USB metadata. IDs are tied to local port
paths and are not permanent spool or device identities.

Paths are hidden by default. `--show-paths` reveals local device paths for
configuration; some operating systems include identifying text in those paths.
Avoid posting that output publicly. Public mode (`CHROMA_PUBLIC=1`) refuses
enumeration before accessing serial metadata.

## Test the Nix in Hardware

1. Close the phone connection and any other program using the Nix.
2. Open **Hardware**, select **Nix Mini 3**, choose **Detect Nix**, and select the device. Repeat detection after
   reconnecting USB if the device path has changed.
3. Place the Nix flush against a flat, fully covered sample area and press
   **Test Nix**. No calibration or settings are written to the device. The test
   does not save automatically or change any filament colors.
4. Review the color and measured Lab. The reference selector switches the view
   between D65/2 and D50/2. It does not relabel or modify the measurement.
5. Choose **Save printed measurement** to retain it in Chroma's local SQLite
   measurement ledger, or **Download reading JSON** to export it. A failed save
   leaves the reading available for retry. Repeating Save does not duplicate it.

**Saved Nix measurements** lists the latest 50 readings for viewing and export.
Each record keeps full-precision D65/2 Lab, both reference results, M2 mode,
firmware and capture time. It is a printed sample with one reading and unknown
repeatability, not a TD reading. Saving from Hardware does not replace a filament color, write
Spoolman or activate a mixing profile. Associating readings with a print
calibration recipe is a separate step.

## Measure a filament's printed color

In **Hardware**, select **Nix Mini 3**, detect and select the connected device,
choose **Save hardware selection**. Saving enables the device for filament
measurements. **Disable measurements** turns this off without forgetting the
selected device. This setting is stored on the Chroma server.

Edit a filament slot and choose **Measure filament**. The measurement screen now
uses the selected Nix. Place it against a printed sample made entirely from
that spool, with its opening fully covered. For sidewall predictions, measure
a sidewall. Enter a unique local spool label and choose **Scan printed sample**.

**Save measurement and use color** saves the reading locally and fills the
editor with measured D65/2° Lab and hex. Existing TD stays unchanged because
Nix does not measure TD. Choose **Use filament** to apply the color to the slot.
The reading is also available under **Saved measurements**. This does not write
to Spoolman or activate a printed-response profile. A mixed-color swatch must
not be used as the color of a single filament.

Unsaved readings expire after ten minutes or when the server restarts. Closing
Hardware discards its pending reading; previously saved records stay in the ledger.
The server accepts at most 16 pending captures and one USB operation at a time.
Public mode disables every Nix endpoint, including saved-reading access.

### USB initialization

The package includes the 21-byte Mini 3 initialization command. No separate
session file or SDK activation is needed by the experimental Python reader.
This command was extracted from NixUniversalSDK 4.2.4 during protocol research;
it is not a calibration profile or a measurement. Inclusion does not imply
vendor endorsement or settle the SDK licensing questions described below.

Existing installations can still use `nix-session.bin` beside `CHROMA_DB`.
`CHROMA_NIX_SESSION_FILE` selects an explicit override. A missing or invalid
explicit override produces an error instead of silently using the bundled file.
The native Pi service user still needs USB serial permissions from the
[Pi guide](raspberry-pi.md). Actual Pi USB capture remains untested.

## Docker diagnostics on Linux

Set `CHROMA_INSTALL_NIX=1` in the local `.env` and rebuild:

```sh
docker compose build web
```

After identifying the device on the Linux host, create a local
`compose.override.yaml`. This example assumes the device is `/dev/ttyACM0`;
replace it with the actual path and group ID. Do not map the printer's serial
port. Use `stat -c '%g' /dev/ttyACM0` to obtain the numeric device group.

```yaml
services:
  web:
    devices:
      - "/dev/ttyACM0:/dev/ttyACM0"
    group_add:
      - "20" # Replace with the device's numeric group ID.
```

```sh
docker compose run --rm --no-deps web spoolsense-chroma nix devices --show-paths
```

USB initialization is included in the image. No session-file mount is needed.

Apply the image and device-mapping changes to the running service:

```sh
docker compose up -d web
```


The container remains non-root. It does not need privileged mode or a mount of
all of `/dev`. USB descriptors may not all be exposed inside a container, so
compare the host and container results. Enumeration does not verify read/write
permissions or successful capture. USB hotplug and reconnect remain hardware
acceptance checks. Docker Desktop on macOS or Windows runs Linux in a VM; this
device mapping alone does not forward host USB into that VM.

## Remaining implementation

1. Confirm the observed Mini 3 protocol and session initialization with the
   vendor. The prototype obtains a device color reconstruction and performs
   independent CIE conversion for D50/2 and D65/2. Compare colored samples with
   the vendor app before accepting these values into calibration profiles.
2. Confirm the terms for publishing the Python adapter in a GPL-3.0-only project.
   The downloaded SDK is not permission to redistribute its binary or source.
   A vendor request draft is in [nix-usb-protocol-request.txt](nix-usb-protocol-request.txt).
3. Connect saved printed readings to a recipe in Print calibration. Hardware
   capture already has explicit approval and JSON export. Exercise unplug/reconnect
   and occupied-port behavior on each target host.
   Device calibration and setting changes must remain separate from measurement.
4. Preserve full-precision Lab, reference illuminant, observer, mode, timestamp,
   instrument, recipe, tile number and print run. Require actual D65/2 data for
   the current calibration format. Do not silently relabel D50 or 10 degree Lab.
5. Keep printed measurements separate from TD1S raw-filament measurements.
   Mixed-recipe readings belong to the print calibration profile, not an
   arbitrary spool. Neither TD nor stability is implied by a Nix color reading.
6. Test on Pi arm64 and Linux Docker with the real device: dependency absent,
   discovery, permissions, unplug/reconnect, occupied device, timeout, repeated
   captures, raw reference preservation, public-mode refusal and explicit save.

## Measurement coupon and holder

Develop a removable coupon with an unobstructed flat sidewall measurement zone
at least 20 by 20 mm. Print it upright so that the measured face is made from
vertical outer walls. Keep labels, seams, corners and supports outside that zone.
Record wall count, width, layer height, infill, thickness and backing because
they can affect translucent samples.

A fixture can hold the finished coupon with that sidewall facing upward and
locate the Mini 3 over its center. Support the coupon from behind without forcing
the sensor off its contact rim. The measurement area must exclude fixture color
and ambient-light gaps. Verify contact geometry and housing clearance on the
actual device before finalizing the fixture. The vendor gives an overall size
of 25 by 40 by 40 mm, not a detailed mechanical drawing.

The optional image has been built and smoke-tested in a Linux arm64 container.
The diagnostic ran with network disabled as UID 10001, with pyserial installed
and the TD1S library absent. It returned an empty candidate list, as expected
without USB passthrough. This verifies packaging, not device access.

Real USB captures have completed on macOS. Pi hardware capture and Docker USB
passthrough remain untested. The official Mac SDK is a local development
reference only.
