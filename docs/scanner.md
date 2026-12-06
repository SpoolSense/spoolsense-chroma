# TD1S setup and first-device test

Chroma includes an optional, host-owned BIQU TD1S reader, a simulated device,
and local capture/approval controls. The simulator and serial replay paths are
tested. Physical TD1S compatibility, USB hotplug on each operating system, and
DIY TD-1 compatibility have **not** been verified. No firmware changes are made.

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

Open the local workbench. **Hardware** lists the simulated device. Edit a palette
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

## When the TD1S arrives

Use a native host installation for the first test, with a data-capable USB cable.
Connect the TD1S to the machine running Chroma, not necessarily the machine whose
browser displays it. Install the optional scanner dependencies:

```sh
uv sync --locked --extra scanner
uv run --extra scanner spoolsense-chroma scanner discover
uv run --extra scanner spoolsense-chroma
```

In **Hardware**, refresh the device list and select the scanner. No serial port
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

## Docker limitations

The default Chroma image omits the optional scanner dependencies and no USB device
is mapped by Compose. Use native installation for initial scanner testing. A
custom Linux image must install the scanner extra. Linux Docker also needs the
specific host device mapped with `--device`/Compose `devices`, the host device's
numeric group added with `--group-add`/`group_add`, and matching permissions for
the non-root application user. See [Docker's device and group options](https://docs.docker.com/engine/containers/run/).

Mapping `/dev/ttyACM0` as an example is not sufficient evidence that a particular
unit uses that path. Confirm its actual node and discovery visibility inside
the container. Unplugging may recreate the node or change its path; restart or
recreate the container with the correct mapping rather than assuming hotplug
will work. Desktop Docker uses a VM: direct macOS/Windows host USB passthrough
is not provided by this setup. A bridge would need separate implementation and
validation. Avoid a privileged container merely to bypass device mapping.

## Integration combinations

| Setup | Available now |
| --- | --- |
| Chroma alone | Manual/catalogue palette, conversion, measurement ledger, scanner simulation. |
| Chroma + TD1S | Local capture, review, explicit ledger save and editor update; physical verification pending. |
| Chroma + Spoolman | Search and select physical spools. Save TD1S readings under the selected spool identity in the local ledger. Remote writes remain in #34. |
| Chroma + SpoolSense middleware | RFID identification and printer assignment sync remain #33 and #35. |
| Full stack | Depends on those integrations; not yet an end-to-end supported workflow. |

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

These checks remain open in #30. RFID identification, remote inventory updates
and full-stack acceptance remain open in #33–37. Automated serial fixtures are
synthetic and do not replace device tests.
