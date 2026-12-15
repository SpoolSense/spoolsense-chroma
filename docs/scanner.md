# TD1S setup and measurement

The filament editor accepts TD separately from color. An approved capture can
apply both values or TD alone while retaining the full reading in the local
ledger. **Automatic** uses the shared sidewall predictor when every palette slot
contains paired original TD1S color and TD values. Saving only TD preserves the
previous color and does not qualify that slot for automatic TD1S prediction.
See [scanner sidewall prediction](scanner-sidewall-prediction.md) for the workflow.

Chroma includes an optional, host-owned BIQU TD1S reader, a simulated device,
and local capture/approval controls. The simulator and serial replay paths are
tested. Physical discovery and repeated captures have also been exercised on
macOS. USB hotplug across platforms, Raspberry Pi operation, DIY TD-1
compatibility and absolute measurement accuracy remain unverified.
No firmware changes are made. [Install Chroma](start-here.md)

For device calibration, follow the [TD1S calibration and reference-check guide](td1s-calibration.md).
The Hardware dialog links the maker's current tools and instructions. After a
capture, **Reference check** reports repeated readings and optional differences
against reference HEX/TD values. **Download check JSON** exports the report.
The check does not save a measurement, adjust the device or change the palette.

## Try the workflow without hardware

For a terminal diagnostic that saves nothing:

```sh
uv run spoolsense-chroma scanner discover --simulate
uv run spoolsense-chroma scanner capture --simulate
```

For the browser workflow on macOS/Linux:

```sh
CHROMA_SCANNER_SIMULATED=1 uv run spoolsense-chroma
```

On Windows PowerShell:

```powershell
$env:CHROMA_SCANNER_SIMULATED = "1"
uv run spoolsense-chroma
```

Open the local workbench. In **Hardware**, select **TD1S**, select the simulated
device, and choose **Save hardware selection** to enable it. Edit a palette
slot, choose **Measure filament**, enter a unique local spool label, and capture.
Review the old/new colors, TD and stability. **Save measurement and use color**
saves the approved reading and fills the editor. **Use filament** applies that
editor to the palette. Capturing alone does not change the palette or database.

Simulation is explicitly labeled. Saved simulator observations have source
`simulated-td1s` and a scope beginning with `simulated:`, separate from real spool
readings.
The simulator does not model the optics of a physical filament. Stop the server
and remove the environment setting before testing real hardware (`unset
CHROMA_SCANNER_SIMULATED` in a POSIX shell, or `Remove-Item
Env:CHROMA_SCANNER_SIMULATED` in PowerShell).

## Connect a TD1S

Use a native host installation for the first test, with a data-capable USB cable.
Connect the TD1S to the machine running Chroma, not necessarily the machine whose
browser displays it. Install the optional scanner dependencies:

```sh
uv sync --locked --extra scanner
uv run --extra scanner spoolsense-chroma scanner discover
uv run --extra scanner spoolsense-chroma
```

In **Hardware**, select **TD1S**, refresh the device list, and select the scanner.
Choose **Save hardware selection** to enable the device. Measure filament uses
this saved selection. **Disable measurements** turns it off without forgetting
the selected device.
No serial port
opens merely from listing devices. Close any other program using the TD1S.
In a filament editor, choose **Measure filament**. Enter a local spool label or
verify the details of the Spoolman spool you selected. Start capture and insert
the sample. The default capture collects three fresh readings within 60 seconds.
Reinsert the sample for another reading if the firmware emits only once per insertion.
Review the result and save only when satisfied. Cancel or close the dialog to
stop a capture. A failed/disconnected capture must be restarted after reconnecting
and refreshing devices; old partial readings are not reused. [Spoolman setup and selection](inventory.md)

An alternative diagnostic prints JSON without saving anything:

```sh
uv run --extra scanner spoolsense-chroma scanner capture --samples 3 --timeout 60
```

With multiple matching devices, pass `--device` using the opaque ID returned by
`scanner discover`. CLI options allow 1–15 samples and a timeout up to 180 seconds.
Fewer than three samples cannot establish the browser's stable-capture condition.

## Reuse a saved reading

Open a palette slot (or **Add filament**) and choose **Saved measurements** in
the filament editor. Search by the local spool label, select a reading, enter
its material, then choose **Use filament**. The picker shows the latest stable
raw-filament reading and the latest approved Nix printed-sample reading for each
local label. The list identifies the reading type and shows color, available TD
and save date.
It works after restarting Chroma and does not require a connected scanner.

Saved TD1S readings do not include the filament's material or brand. Selecting one
clears those fields instead of copying them from the previous spool. A saved Nix
printed reading replaces only the color and preserves the editor's material,
brand and TD. The original
reading stays unchanged. To save a named catalogue entry with those details,
check **Save to local catalogue** before choosing **Use filament**.

Unstable and simulated readings are excluded. For measurements attached to a
Spoolman spool, use **Choose from Spoolman**. Saved measurements are unavailable
on public sites.

## What the reader does

The optional adapter pins MIT-licensed `biqu-td1s==1.0.0` and BSD-licensed
`pyserial==3.5`. Upstream's [release implementation](https://github.com/j-mak/biqu-td1s/blob/371470d0e7d8e405eb9ca2a18cc9d09375fbb984/td1s/td1s.py)
identifies USB vendor/product `E4B2:0045`, listens at 115200 baud, and parses
TD/hex CSV fields. Chroma wraps it with bounded frames, read timeouts and an input
buffer reset at capture start. It sends no measurement commands, firmware
updates, printer commands or RFID writes. The adapter does not expose a firmware
version query. Its license notice is bundled with the application.

One backend worker serializes discovery and port access. An active capture blocks
another browser's capture. Random per-capture tokens restrict status, cancel and
save operations to the initiating workflow; an old response cannot retarget a
different spool identity. Up to sixteen recent captures remain in memory for
roughly ten minutes. Only explicit approval persists a stable result. Do not run
multiple web worker processes for a shared scanner; use the supplied single-process
server. Close other scanner software, including terminal diagnostics, before
capturing through the web UI.

The result uses per-channel median sRGB and median TD, preserving the samples and
timestamps. Three or more samples are marked stable when no RGB channel spans
more than 6/255 and TD span is within the larger of 0.1 mm or 10% of median TD.
These are repeatability heuristics, not a calibration or accuracy guarantee.
Outliers affect the stability flag even if the median resists them. Malformed,
overlong and idle frames are ignored. No valid readings before the deadline
produces a timeout. Physical firmware idle behavior still needs verification.

Lab derived from scanned hex is labeled **derived**, never measured Lab. TD is
recorded in millimeters and does not change the color-mixing math. The measurement
ledger preserves raw-filament provenance and the chosen spool identity. See
[measurement schema](measurements.md) for selection and export.

## Operating systems and permissions

pySerial provides backends for Linux, macOS and Windows, but that does not establish
physical TD1S support on every platform. On Debian/Raspberry Pi OS, inspect the
device node's group. If it is `dialout`, add the account running Chroma to that
group and log out/in or restart its service. This follows [pySerial's permission
guidance](https://pyserial.readthedocs.io/en/latest/appendix.html#permission-denied-errors).

An administrator can use a device-specific udev rule if the default permissions
do not grant that group access:

```udev
SUBSYSTEM=="tty", ATTRS{idVendor}=="e4b2", ATTRS{idProduct}=="0045", GROUP="dialout", MODE="0660"
```

Place it in `/etc/udev/rules.d/70-chroma-td1s.rules`, reload the udev rules and
replug the device. Confirm the group exists and the service user belongs to it.
Chroma does not install this rule or change permissions automatically.

On macOS, check System Information → USB and the native discovery command. On
Windows, check Device Manager → Ports and discovery. If the USB device itself
is absent, try a known data cable and another port before changing Chroma.
If it appears but discovery finds nothing, record the displayed USB vendor/product
IDs and firmware version from the device for diagnosis. Do not guess a serial
port or install an unrelated driver. Serial permissions and exclusive-access
behavior must be verified on the actual host.

## Docker scanner setup

Connect the TD1S to the Linux Docker host. The image includes scanner
dependencies by default; `CHROMA_INSTALL_SCANNER=0` opts out.
Find the detected tty with `udevadm monitor --subsystem-match=tty` while
connecting the TD1S. If Linux supplies a `/dev/serial/by-id/` symlink, it can
identify the device across reconnects. Use `readlink -f` on it to find the
current tty node. Keep device serial numbers out of tracked configuration.

Check the numeric group and the mode of the detected tty. This command uses
`/dev/ttyACM0` as an example.

```sh
stat -c '%a %g %n' /dev/ttyACM0
```

Leave `compose.yaml` unchanged. Create a local `compose.override.yaml` next to
it with the device and group:

```yaml
services:
  web:
    devices:
      - "/dev/ttyACM0:/dev/ttyACM0"
    group_add:
      - "20"
```

Docker Compose merges this file with `compose.yaml` automatically. Git ignores
it, so source updates do not overwrite these settings. Check the branch with
`git branch --show-current`: use `git pull --ff-only origin main` on `main`, or
`git pull --ff-only origin dev` on `dev`. Keep the selected branch. Map the actual tty
at the same path inside the container so Linux serial discovery can match
it to USB metadata. Replace the example group number with the one printed by
`stat` and ensure that group has read/write permission on the host node. The
image runs as a non-root user and needs only the mapped device and group.

```sh
docker compose up -d --build
docker compose exec web python -c 'import serial, td1s; print(serial.VERSION)'
docker compose exec web spoolsense-chroma scanner discover
```

Unplugging can remove the mapped node. On reconnect, confirm the current path
and group, update the mapping if needed and run `docker compose up -d
--force-recreate web`. Refresh the Hardware device list and start a new capture.
The device mapping is resolved when the container starts. This setup targets
Linux Docker Engine. Docker Desktop on macOS or Windows runs inside a VM and
would need separate USB passthrough. [Docker device and group options](https://docs.docker.com/engine/containers/run/)

On a printer Pi, install the scanner extra in Chroma's dedicated Python 3.12
environment and grant the service account serial access. [Native Pi service](raspberry-pi.md#native-service-on-the-printer-pi)

## Integration combinations

The accepted integration plan supports two measurement workflows. An **inline
TD1S** is mapped to one printer slot and uses only that slot's verified loaded
spool; staged candidates do not qualify. A **desk TD1S** defaults to manual
Spoolman selection, with optional RFID from a separate reader excluded from
middleware configuration. Configure these associations in **Integrations**, then select inline mode
in the measurement dialog when using a mapped device. See [decision 4](integration-plan.md#decision-4-inline-and-desk-td1s-workflows).

After changing a printer connection's URL or inventory provider, map its
inline TD1S to the intended physical slot again before capturing a reading.

| Setup | Available now |
| --- | --- |
| Chroma alone | Manual/catalogue palette, conversion, measurement ledger, scanner simulation. |
| Chroma + TD1S | Local capture, review, explicit ledger save and editor update; basic macOS captures exercised, broader hardware acceptance outstanding. |
| Chroma + Spoolman | Search and select physical spools. Save TD1S readings under the selected spool identity in the local ledger. Remote saves require a separate review in Integrations. |
| Chroma + SpoolSense middleware | Versioned Klipper slot inventory, one connection per printer; requires the companion API. |
| Chroma + SpoolSense RFID scanner | Direct tag identity via MQTT, or HTTP polling without a broker. |
| Chroma + Home Assistant | Bambu tray inventory through explicitly ordered ha-bambulab entities. |
| Full stack | Software workflows require physical acceptance on the target hardware. |

See the accepted [integration decisions](integration-plan.md).
Remote saves go directly to Spoolman spool extras, with explicit review and field-creation consent.
The printer Pi uses the native service. A separate Docker host needs its own
TD1S USB connection. A normal printer-bound scan/load is intended for inline
measurement. Desk RFID uses a separate unlisted reader;
that reader may still apply pending deductions to its tag and sync it to
Spoolman under its own firmware behavior. Chroma sends no tag or printer command.

Inline capture pins the device mapping, printer scope and loaded spool. Approval
checks them again and rejects changed, staged, unknown or disconnected identity.
The rejected reading remains inspectable until the capture expires; rescan after
correcting identity. Without a provider transition sequence, an unobserved change
away and back between checks cannot be detected.

For desk RFID, install the optional MQTT dependency with
`uv sync --locked --python 3.12 --extra scanner --extra rfid`. Without a broker,
HTTP status polling requires no MQTT dependency. Allow the tag state and
availability subscriptions on the broker. Present a fresh tag after connecting
to establish current presence. Configure the scanner host alongside the broker
to verify held tags via HTTP after three minutes and when selecting the spool.
For broker-only setup, scan again after three minutes. Removing a tag or losing
the connection clears the selectable identity. **Identify desk spool**
shows the resolved spool for review before selection. Configure the reader and
Chroma for the same Spoolman instance. Scanner status supplies a numeric spool
ID without the Spoolman server identity, and separate instances can reuse IDs.
Check **This scanner uses the same Spoolman server configured in Chroma** in
reader settings to allow its numeric ID when the active spool has no conflicting
UID link. Confirm again after changing readers, the active reader endpoint or
the configured Spoolman server. Otherwise Chroma uses the tag UID and checks
for matches across the complete active spool list. If the list spans multiple
pages, Chroma verifies that the active spool IDs and UID links agree across two
reads. Review the displayed spool before using it. Choose a spool manually if Chroma
cannot read the complete list or identify a unique match.

Scanner routes and controls are disabled in public mode. A public website cannot
use a visitor's USB scanner through this host service. Use a local instance for
measurement. Captures using a local spool label need no inventory connection.

## Hardware acceptance checklist

Record the host OS, device firmware and observed results, without publishing
unique serial numbers or private inventory identifiers:

1. Start with no device: conversion still works and Hardware reports no device.
2. Plug in and refresh: one TD1S appears; capture opens it successfully.
3. With no filament, verify no false valid measurements are produced.
4. Capture three readings from the same sample; compare displayed HEX/TD to the
   TD1S display and inspect the retained raw samples.
5. Cancel, unplug during capture, then reconnect: each failure is clear, and a
   new capture uses fresh samples without restarting the entire application.
6. Try another browser during capture: it receives a busy response and cannot
   read, cancel or save the first browser's capture without its token.
7. Approve a stable reading, verify its spool identity and exported provenance,
   then apply it to a palette and convert the reference model.
8. Repeat on physical Raspberry Pi hardware and check permissions and resource use.

Basic macOS discovery and repeated captures were exercised with a physical TD1S
on December 8, 2026. Two Sky Blue captures returned TD 3.3 mm with nearby colors
`#5AC3FF` and `#5BC4FF`; a fluorescent sample was rejected as unstable. These
observations check communication and repeatability, not calibrated accuracy.
The complete checklist remains tracked in #30. The integration implementation
issues #32–35 are closed; deployment acceptance remains in #37 and device
calibration checks in #38. Automated serial fixtures do not replace device tests.

**Hardware → Device calibration** provides an optional host-side correction.
It requires independently known references, separate validation samples and an
explicit profile selection for each measurement. Original readings remain in
the approved record. This does not calibrate the firmware; see the
[correction workflow](td1s-calibration.md).

To include MQTT support in Docker, set `CHROMA_INSTALL_RFID=1` when building,
independently of TD1S support. MQTT defaults off; TD1S defaults on. HTTP RFID status
needs no extra dependency. The MQTT connection is a LAN integration; its current
settings do not expose TLS certificates. Use a trusted broker network.

### Spoolman field compatibility

For Spoolman 0.22 and later, measurement saves send only Chroma's `chroma_*`
fields. Unrelated fields, including RFID identities, are not sent back.
Older servers replace the entire extra map, so Chroma preserves and checks that
map before writing. Those servers cannot protect against another client changing
unrelated fields between the final read and write; upgrading is recommended.

Spoolman 0.22 through 0.25 cannot clear an existing typed extra field. If a new
reading omits a value that is already on the spool, Chroma keeps the measurement
locally and asks for an upgrade to 0.26 or later before saving remotely. It does
not substitute zero, retain a stale optical value or delete a shared field.
