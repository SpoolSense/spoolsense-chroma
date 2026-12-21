# Start here

Chroma runs on your own machine and opens in a browser. It converts a multicolor
3MF into filament recipes, then downloads a new 3MF for your slicer. It does not
control your printer. Spoolman, SpoolSense, TD1S and Nix Mini 3 are optional.

New installations use stable `main`. Development builds are an explicit option;
existing installations retain their selected update channel.

Choose a setup:

| Where Chroma will run | Use |
| --- | --- |
| Raspberry Pi alongside Klipper or a similar printer stack | [Native service](#raspberry-pi-with-klipper), with a separate Python environment and resource limits |
| Mac with USB scanners | [Native Mac installer](macos.md), with a desktop launcher |
| Windows with USB scanners | [Native Windows installer](windows.md), with a desktop shortcut and tested USB capture |
| Linux computer or home server | [Docker Compose](#docker-on-a-local-computer-or-server), with persistent storage |
| Mac or Windows without USB scanners | Docker Compose for the browser workbench; USB forwarding is not included |

Color predictions are estimates. Download a color sample or coupon to check a
recipe before committing to a large print.

## Raspberry Pi with Klipper

Use 64-bit Raspberry Pi OS or Debian with systemd and a free port, normally
8000. Run `uname -m`: a 64-bit ARM system reports `aarch64`. Install Git first;
`git --version` should work. The installer also needs curl, sudo, iproute2
(for `ss`) and the systemd tools (`systemctl`, `systemd-analyze`), which
`sudo apt install git curl sudo iproute2` covers along with Git; Debian and
Raspberry Pi OS already provide the rest it checks (`dpkg`, `getent`, `stat`,
`tar`, `sha256sum`, `install`). It names anything missing and stops. The
installer then sets up everything else it provisions: the pinned uv download,
a separate uv-managed Python 3.12 for Chroma, the locked dependencies, the
service account, folders and service. It does not change the system
Python or the Klipper, Moonraker and middleware environments.

### Install the service

Run these as your normal login user, not as root. The installer asks for `sudo`
when it creates the service account, folders and service.

```sh
git clone --branch main https://github.com/SpoolSense/spoolsense-chroma.git
cd spoolsense-chroma
./scripts/install.sh
```

It checks the system, then asks four questions:

1. **Allow other devices on your network to open Chroma?** The default is no,
   which keeps Chroma on the Pi's localhost address. If you answer yes, enter
   the names or IPv4 addresses you will type in the browser, such as
   `chroma.example.com`. Wildcards are not accepted.
2. **Port.** Press Enter for 8000.
3. **Install TD1S scanner support?** Adds the `scanner` extra and gives the
   service account serial access. The TD1S does not need to be connected.
4. **Install MQTT support for an RFID reader?** Adds the `rfid` extra. Spoolman
   and scanners that connect over HTTP work without it.

The installer lists what it will set up and waits for you to confirm. Nothing
changes before that. It creates:

| What | Where |
| --- | --- |
| Program and its Python environment | `/opt/spoolsense-chroma` |
| Databases, measurements and connection settings | `/var/lib/spoolsense-chroma` |
| Service and its account | `spoolsense-chroma.service`, `spoolsense-chroma` |
| Your installer answers | `/etc/spoolsense-chroma/installer.conf` |

When it finishes it prints the address to open and the status and log commands.
Set up printers, Spoolman, Home Assistant and scanners afterwards in the web
page; the installer does not ask for them.

The supplied service sets `Nice=10`, `CPUQuota=100%`, one compute job, one upload
at a time, and one BLAS/OpenMP thread. The quota permits one logical CPU's worth
of time across Chroma's threads. It does not reserve a dedicated core or guarantee
Klipper timing. Try conversions with the printer idle first. Physical Pi load
testing remains outstanding. [Resource checks](raspberry-pi.md#native-service-on-the-printer-pi)

### Open it from your computer

With the default answer, the service listens only on the Pi's localhost address.
On your computer, open an SSH tunnel, replacing the example user and host:

```sh
ssh -N -L 8000:127.0.0.1:8000 pi-user@chroma.example.com
```

Leave that terminal open and visit <http://127.0.0.1:8000> on your computer.
If local port 8000 is occupied, use `-L 8001:127.0.0.1:8000` and open port 8001.

If you allowed network access, open `http://chroma.example.com:8000` using one of
the names you entered. Chroma has no login. Anyone who can reach this instance
can use its shared settings and integrations, including approved measurement
saves. Keep it on a trusted network.

### Change your answers or repair the service

Run `./scripts/install.sh` again at any time. Your previous answers are the
defaults, so pressing Enter keeps the current access, port and extras. A repeat
run keeps everything in `/var/lib/spoolsense-chroma`, restarts only Chroma and
does not download a newer Chroma. To update, see [Keep your data](#keep-your-data).

The installer writes the address, port and allowed hosts to
`/etc/systemd/system/spoolsense-chroma.service.d/10-spoolsense-installer.conf`.
It replaces only that file and the base unit. Drop-ins you add with
`sudo systemctl edit spoolsense-chroma.service` are left alone and take priority.

### If setup stops

The installer names the step that failed and says whether anything was changed.
Useful checks:

```sh
systemctl status spoolsense-chroma.service
sudo journalctl -u spoolsense-chroma.service -n 50
sudo ss -ltnp
```

Fix the cause and run the installer again. It stops instead of taking over an
existing `spoolsense-chroma` account or folder it does not recognise. To do the
steps by hand, follow the [manual instructions](raspberry-pi.md#native-service-on-the-printer-pi).

## Docker on a local computer or server

Install Git and Docker with Compose. Linux hosts can use
[Docker Engine](https://docs.docker.com/engine/install/); macOS and Windows can
use [Docker Desktop](https://docs.docker.com/desktop/). Verify
`docker compose version` works. No Python installation is needed on the host.

On Linux, Docker commands need `sudo` unless your user is in the `docker` group.
Either put `sudo` in front of each `docker` command in this guide, or follow
Docker's [post-installation steps](https://docs.docker.com/engine/install/linux-postinstall/)
to add your user to that group. Membership gives root-level access to the host.

```sh
git clone --branch main https://github.com/SpoolSense/spoolsense-chroma.git
cd spoolsense-chroma
docker compose up -d --build
docker compose ps
```

Open <http://127.0.0.1:8000> on the Docker host. If the page does not open, inspect
`docker compose logs --tail 50 web` and check that port 8000 is free. For a remote
host, use the SSH tunnel above or enable LAN access explicitly.

For a different local port, put `CHROMA_PORT=8001` in a local `.env` file next to
`compose.yaml`, run `docker compose up -d`, and open <http://127.0.0.1:8001>.

For LAN access, add the following to `.env`. Replace `192.168.1.50` with the
Docker host's actual name or IP, exactly as you will type it in the browser,
without the port:

```dotenv
CHROMA_BIND=0.0.0.0
CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.50
```

Apply it with `docker compose up -d` and open `http://192.168.1.50:8000`. To use
a host name as well, add it to the same comma-separated list, for example
`localhost,127.0.0.1,192.168.1.50,chroma.example.com`. If the browser shows
`Invalid host header` (HTTP 400), the name or IP in the address bar is missing
from `CHROMA_ALLOWED_HOSTS`. Add it and run `docker compose up -d` again.
The same no-login limitation applies. Do not expose local mode to the internet.
[Public hosting](deployment.md) uses a separate restricted mode.

The named `catalogue` volume stores catalogues, measurements, correction profiles
and connection settings. `docker compose down` preserves it; `docker compose down -v`
deletes it. Keep local settings in `.env` and `compose.override.yaml`. Git ignores
both, so they stay private and later updates still pull cleanly.

### Optional TD1S in Docker

The Docker image includes TD1S dependencies by default. On a Linux Docker host,
identify the TD1S device node and its numeric group. Leave `compose.yaml` unchanged. Create a
`compose.override.yaml` next to it with that node and group:

```yaml
services:
  web:
    devices:
      - "/dev/ttyACM0:/dev/ttyACM0"
    group_add:
      - "20"
```

Docker Compose merges this file with `compose.yaml` automatically. Rebuild with
`docker compose up -d --build`.
[USB setup and permissions](scanner.md#docker-scanner-setup)

Docker Desktop runs Linux inside a VM; the Linux device mapping alone does not
provide macOS or Windows USB access. For a TD1S on those systems, use a
[Mac installer](macos.md) or [Windows installer](windows.md),
or connect it to a Linux Chroma host. Real Windows and Mac USB captures have
passed with TD1S and Nix Mini 3.

## Your first conversion

1. The page opens with a numbered 16-color reference. Set the physical palette to
   the filaments actually loaded, in the same slot order as your printer. Remove
   unused example slots. The starting palette is synthetic. Drag the grip beside a
   filament to reorder slots, or focus its grip and use the up/down arrow keys.
   Measurements and manual recipe ingredients follow the filament. Reordering
   clears any active print calibration or printed response profile tied to the
   previous slot order.
2. Edit a slot and select a catalogue. Choose **Download catalogue**, then search
   by name, brand or material. You can also enter a hex color or measured Lab.
   Do not treat catalogue hex values as measurements of your own spool.
3. Compare the original and converted previews. Drag either view to rotate both.
   Numbers and recipe percentages identify colors without relying on red/green
   distinctions. The conversion predicts sidewall appearance.
4. Choose your slicer and **Download converted 3MF**. OrcaSlicer needs no profile
   bundle on the server. Bambu export needs the stock BBL profiles described below.
5. Open the file in the supported slicer, check your printer, physical slot
   mapping, nozzle, layer height and bed placement, then slice. Check a small
   print before converting a large model. Judge the vertical faces, not just tops.

Complete portable Orca slicing validation is **awaiting testing**.
For **OrcaSlicer 2.5.3**, apply the published color settings to your own printer
and process. The file carries no printer preset. [Orca instructions](orca-export.md)

For **Bambu Studio 2.9.2.62**, the current export targets P3C with 0.4 mm nozzles
and the 0.20 mm Standard process. Chroma only needs the `resources/profiles/BBL`
folder that comes with Bambu Studio. If you run Chroma on a server or Raspberry Pi,
you can copy that folder from another computer without installing Bambu Studio
on the Chroma host.

- On macOS and Windows, Chroma detects standard Bambu Studio installations.
- On Linux or with a custom installation, set `CHROMA_BAMBU_PROFILES` to the
  `BBL` folder on the Chroma host. For a Linux desktop, Bambu Studio is available
  from the [Bambu Studio releases page](https://github.com/bambulab/BambuStudio/releases).
- For Docker, copy the `BBL` folder to `profiles/BBL` in the checkout, set
  `CHROMA_PROFILE_SOURCE=./profiles/BBL` in `.env`, and recreate the service with
  `docker compose up -d`.

[Bambu profiles and limits](bambu-3mf-format.md)

## Add measurements and inventory when needed

Enter each integration address as the Chroma host reaches it. When Chroma runs in
Docker, `localhost` and `127.0.0.1` mean the Chroma container itself, not the
Docker host or another service. This applies to every address you enter: the
Spoolman URL, the SpoolSense middleware URL (port 5001), Home Assistant, the
scanner HTTP API and the MQTT broker. Use the LAN IP or name of the machine that
runs the service. If Chroma runs in Docker on the same Pi as the service, use
that Pi's LAN IP, for example `http://192.168.1.50:5001` for middleware. The
service must listen on that address, not only on its own localhost.

- **TD1S on the Pi:** run `./scripts/install.sh` again and answer yes to TD1S
  scanner support. The manual commands and device checks are in
  [Pi setup](raspberry-pi.md#native-service-on-the-printer-pi).
  Use **Settings → Hardware**, then **Measure filament** from a palette slot. Review and
  save the capture explicitly. [Measurement workflow](scanner.md)
- **Spoolman:** open **Settings → Spoolman**, enter the URL reachable from the Chroma host,
  test the connection and save. Select a spool before measuring it. Approval
  saves locally; sending it to Spoolman requires a second review under
  **Settings → Integrations**. [Setup](inventory.md)
- **Printer slots and RFID:** **Settings → Integrations** connects Klipper inventory through
  SpoolSense middleware and Bambu trays through Home Assistant. Desk RFID uses a
  separate reader; inline measurement requires a verified loaded spool.
  MQTT needs the `rfid` extra: answer yes to MQTT support in the Pi installer,
  or set `CHROMA_INSTALL_RFID=1` for Docker.
  [Integration plan](integration-plan.md)
- **Calibration:** device firmware calibration, Chroma software correction and
  measured printed recipes are different steps. Start with device-reported
  readings unless you have known references for a correction profile.
  [Device correction](td1s-calibration.md) · [Printed recipes](print-calibration.md)

## Keep your data

The Pi service stores data in `/var/lib/spoolsense-chroma`; Docker uses `/data`
inside the `catalogue` volume. Back up the whole data directory with Chroma stopped
for a consistent copy, including SQLite sidecars and private settings files.
Keep those backups private because connection settings can contain credentials.
The browser palette and exported print-calibration JSON need their own copies.
Uploaded models are discarded after processing; keep the originals and downloads.

For later updates, back up first. Installer-managed Pi/Linux installations use
`spoolsense-chroma-update`. This keeps the saved extras
and service settings, and attempts recovery if the updated application fails.
[Update instructions, including older installations](native-updates.md).

For Docker, check the current branch with `git branch --show-current`. On `main`,
update with `git pull --ff-only origin main`; on `dev`, use
`git pull --ff-only origin dev`. Then run `docker compose up -d --build`.
If the checkout is on another branch, stop and check its intended update source.
Do not pull `main` into a `dev` checkout to switch channels. Local Docker settings belong
in `.env` and `compose.override.yaml`, which Git ignores, so the pull stays
clean. If you edited `compose.yaml` for a TD1S earlier, move those lines to
`compose.override.yaml` first, then run `git restore compose.yaml`. A Git
conflict should be reviewed before continuing; do not reset away local settings
or work.
