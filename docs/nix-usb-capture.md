# Experimental Nix Mini 3 USB capture

On December 10, 2026, a Mini 3 completed three M2 captures over USB serial using
Python and pyserial on macOS. No vendor runtime or evaluation license was used
for those captures. A firmware read reported F1.1.2. All three scans returned
complete data and status 1, with no reported ambient-light, saturation or
low-power flags. The tests did not alter device calibration or stored settings.

The sample was a user-owned WhiBal gray card, not the supplied Nix calibration
reference. It was used for repeatability and app comparison, not as a known Lab
standard. The phone app reported D50/2 degree M2 Lab **70.11, -0.33, 3.11**.
Independent CIE conversion of the first USB reading gave
**70.0596, -0.3529, 3.0650**, a CIEDE2000 difference of **0.0652**.
The three USB readings differed from the app by 0.0652 to 0.1426, with a maximum
pairwise difference of 0.1113. These are separate scans of one sample; they do not
establish accuracy across colors or hosts. No correction was fitted to the card.

A second comparison used the supplied Nix diagnostics tile as a normal sample,
without running calibration. The phone app reported D50/2 degree M2 Lab
**91.07, 0.22, -3.87**, hex **#E3E5ED**. Three direct USB captures through
`nix_transport.py` returned Lab **91.0655, 0.1888, -3.8413**;
**91.0571, 0.2005, -3.8480**; and **91.0540, 0.2151, -3.8430**.
All three produced **#E3E5ED**, with CIEDE2000 differences from the app of
0.0511, 0.0346 and 0.0259. Maximum pairwise difference was 0.0389, and every
capture returned clean status 1. These two comparisons cover neutral samples.

A third comparison used a green sample. The phone app reported D50/2 degree M2
Lab **58.03, -52.56, 26.97**, hex **#00A159**. Three direct USB captures gave
Lab **58.1763, -52.4062, 27.1461**; **58.1758, -52.4035, 27.1316**; and
**58.1692, -52.3991, 27.1102**. All produced **#00A15A** and clean status 1.
CIEDE2000 differences from the app were 0.1685, 0.1652 and 0.1564; maximum
pairwise difference was 0.0158. The one-code blue-channel difference in the
rounded display color is recorded rather than corrected. Agreement now covers
gray, near-white and this green sample on macOS. It does not establish absolute
instrument accuracy, full-gamut agreement, or Pi/Docker hardware operation.

`nix_transport.py` contains the experimental reader and independent color
conversion. It requires an exact Mini 3 USB identifier, exclusive serial access,
bounded reads and a clean scan status. It rejects public-mode access and does
not save measurements to the palette or Spoolman. The reconstructed response is
not advertised as independent spectral measurement capability.

A local diagnostic command is available for development:

```sh
uv run --no-sync spoolsense-chroma nix devices
uv run --no-sync python tools/nix_usb_probe.py --session-file /path/to/local-session.bin
```

With several devices attached, copy the chosen device's `id` from the discovery
JSON and pass `--device-id ID_FROM_DISCOVERY` to the probe. Discovery does not open
a serial port. The probe requires an exact Mini 3 USB identifier and refuses an
ambiguous selection. Run discovery again after reconnecting if the port changes.

The session initialization packet is provisioned separately and is not committed
or printed. It is distinct from an SDK evaluation license. No SDK binaries,
decompiled source or real session keys are included. Packaging that initialization
for public installations remains unresolved; the local hardware experiment does
not settle redistribution terms. The Hardware page supports explicit capture,
review, save and JSON export when this local file has been provisioned.

## Development status

The optional `nix` extra installs pyserial independently of TD1S support:

```sh
uv sync --locked --extra nix
```

Keep other extras used by the installation when syncing. The local probe requires
a separately provisioned session initialization file. That file is not included.
No measurement is saved to a filament palette, Spoolman, or a calibration profile
by this command. The reader refuses `CHROMA_PUBLIC=1` before accessing USB.

The current reader identifies Mini 3 USB VID/PID 0x2AF6/0x000A and uses exclusive
115200 baud serial access. It supports only session initialization, firmware read,
M2 scan and result reads. It rejects incomplete responses and device warnings,
and closes the serial port after success or failure. Error messages do not expose
local device paths. A requested device uses the same opaque path hash as USB
discovery; ambiguous devices require selection rather than choosing the first.

The protocol was investigated against the locally downloaded Windows SDK 4.2.4.
Only independent Python code and synthetic test responses are included here.
Reference: [vendor package](https://www.nuget.org/packages/NixUniversalSDK/4.2.4).
The color conversion uses the existing colour-science dependency and preserves
D50/2 and D65/2 Lab separately. RGB is a clipped display approximation.

Remaining work includes linking readings to print-calibration recipes, session
initialization provisioning for public releases, wider color comparisons, and real Raspberry Pi
and Linux Docker USB tests. A browser running on a different computer cannot
provide its USB device to the Chroma server.
