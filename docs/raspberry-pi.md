# Self-host on a Raspberry Pi

Run Chroma as a native systemd service on a Pi that also runs Klipper. Use
Docker Compose on a separate Linux host, including a dedicated Pi. Connect
the TD1S to the host running Chroma.
For a guided first installation and conversion, see [Start here](start-here.md).
Use stable `main` for these instructions. The `dev` branch is for development builds.

## Native service on the printer Pi

The [guided installer](start-here.md#raspberry-pi-with-klipper) performs the
steps in this section: run `./scripts/install.sh` from a cloned checkout. Use
the manual commands below to troubleshoot, or on a system the installer does
not support. The installer records its answers in
`/etc/spoolsense-chroma/installer.conf` and writes access settings to the
`10-spoolsense-installer.conf` drop-in. It leaves other drop-ins alone.

On a rerun, the installer checks that the managed checkout belongs to the
service account before stopping Chroma. The root-owned uv executable is an
intentional exception. If another account owns files, the installer reports
the first path and a repair command. Review that command before running it;
the installer does not change ownership automatically.

Use 64-bit Raspberry Pi OS. Check `uname -m` for `aarch64` and `sudo ss -ltnp`
for a free port. Chroma defaults to port 8000. The usual Moonraker port is
7125, middleware REST port is 5001, and Mainsail/Fluidd HTTP port is 80.

With Git and [uv](https://docs.astral.sh/uv/getting-started/installation/)
installed, create the dedicated service account and source checkout. These
paths match the supplied unit.

```sh
sudo useradd --system --user-group --no-create-home \
  --home-dir /var/lib/spoolsense-chroma --shell /usr/sbin/nologin spoolsense-chroma
sudo install -d -m 0700 -o spoolsense-chroma -g spoolsense-chroma /var/lib/spoolsense-chroma
sudo install -d -o spoolsense-chroma -g spoolsense-chroma /opt/spoolsense-chroma
sudo -u spoolsense-chroma -H git clone --branch main https://github.com/SpoolSense/spoolsense-chroma.git /opt/spoolsense-chroma
cd /opt/spoolsense-chroma
sudo install -D -m 0755 "$(command -v uv)" /opt/spoolsense-chroma/.local/bin/uv
sudo -u spoolsense-chroma -H env UV_CACHE_DIR=/opt/spoolsense-chroma/.local/cache/uv UV_PYTHON_INSTALL_DIR=/opt/spoolsense-chroma/.local/share/uv/python .local/bin/uv sync --locked --python 3.12 --managed-python --no-dev
```

The interpreter, dependency cache and virtual environment stay under
`/opt/spoolsense-chroma`. The private data directory is created with mode
0700, without copying shell startup files from `/etc/skel`.

The interpreter and virtual environment belong to Chroma. Bookworm's system
Python 3.11 is too old for Chroma, and Klipper and middleware keep their own
Python environments. The service stores the catalogues, measurement ledger
and private inventory settings in `/var/lib/spoolsense-chroma`.

For a TD1S, connect it directly to the Pi and run the sync with the scanner
extra before starting the service. Inspect the actual tty's permissions. If
its group is `dialout`, add the service account to that group.

```sh
sudo -u spoolsense-chroma -H env UV_CACHE_DIR=/opt/spoolsense-chroma/.local/cache/uv UV_PYTHON_INSTALL_DIR=/opt/spoolsense-chroma/.local/share/uv/python .local/bin/uv sync --locked --python 3.12 --managed-python --no-dev --extra scanner
sudo usermod -aG dialout spoolsense-chroma
sudo -u spoolsense-chroma -H .venv/bin/spoolsense-chroma scanner discover
```

For an MQTT RFID reader, add `--extra rfid` to the same sync command. Keep
every extra you use on each later sync.

Install the unit and check it before starting Chroma.

```sh
sudo install -m 0644 deploy/spoolsense-chroma.service /etc/systemd/system/spoolsense-chroma.service
sudo systemd-analyze verify /etc/systemd/system/spoolsense-chroma.service
sudo systemctl daemon-reload
sudo systemctl enable --now spoolsense-chroma.service
systemctl status spoolsense-chroma.service
curl -fsS http://127.0.0.1:8000/ >/dev/null
```

To open the workbench from another machine, use the SSH tunnel below. For a
port override or deliberate LAN binding, edit a service drop-in with `sudo
systemctl edit spoolsense-chroma.service`. Clear `ExecStart` and add the same
command with your chosen address and port. Add `CHROMA_ALLOWED_HOSTS` through
an `Environment=` entry when users connect through a LAN hostname or IP. Reload
the units and restart Chroma. Chroma has no login, and the host allowlist only
checks the HTTP Host header. [Access guidance](deployment.md)

The unit sets `CPUQuota=100%` for one logical CPU's worth of time across all
Chroma threads and children. `Nice=10` lowers scheduling priority. The compute
and upload limits are both one, and BLAS and OpenMP each use one thread. To
verify on a running Pi with cgroup v2, check the effective service settings
and its quota. `cpu.max` should show two equal numbers, such as `100000 100000`.

```sh
systemctl show spoolsense-chroma.service --property=Nice,CPUQuotaPerSecUSec,ControlGroup
cg=$(systemctl show spoolsense-chroma.service --property=ControlGroup --value)
sudo cat "/sys/fs/cgroup${cg}/cpu.max"
```

Heavy conversions can still affect Klipper timing. Run initial measurements
of resource use and conversion tests with the printer idle. Use a controlled
print test to assess co-residency on the actual hardware.

Restart Chroma after adding a serial group or changing the installed extra.
After a USB disconnect, reconnect the TD1S, refresh the Hardware list and
start a fresh capture. If discovery still fails, recheck its device node and
group. [Scanner setup and permissions](scanner.md)

## Docker Compose on a separate host

For a dedicated Pi, use a Raspberry Pi 4 or 5 running 64-bit Raspberry Pi OS
and Docker Engine with the Compose plugin. Compose builds the app from the
checkout using locked dependencies on Python 3.12. [Raspberry Pi OS](https://www.raspberrypi.com/documentation/computers/os.html) · [Docker Engine on Debian](https://docs.docker.com/engine/install/debian/)

From the checkout on the Docker host, run these commands.

```sh
docker compose up -d --build
docker compose exec web spoolsense-chroma sync --source ofd
```

Both deployments default to `http://127.0.0.1:8000` on the Chroma host. To
open it from another computer, forward port 8000 over SSH.

```sh
ssh -L 8000:127.0.0.1:8000 pi-user@chroma.example.com
```

Substitute your Pi username and hostname, then open `http://localhost:8000` in your browser. The catalogue and manual measurements use the `catalogue` Docker volume. `docker compose down` preserves the volume. Removing it deletes the database.

### Access from the local network or the internet

For LAN access, add these settings to a local `.env` next to `compose.yaml`. Replace `chroma.example.com` with the Pi's actual LAN hostname or IP address. Use that same hostname or IP in the browser with port 8000.

```dotenv
CHROMA_BIND=0.0.0.0
CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,chroma.example.com
```

Chroma has no login. Clients that can reach local mode can use its shared settings
and available catalogue, inventory and scanner functions. Expose it only as an
explicit trusted-network choice.
For internet access, keep the loopback binding and use `CHROMA_PUBLIC=1` behind
an HTTPS reverse proxy. Include the public domain in `CHROMA_ALLOWED_HOSTS` and
configure `FORWARDED_ALLOW_IPS` for the proxy peer Chroma sees inside the
container. [HTTPS proxy setup](deployment.md#https-reverse-proxy)
Apply settings with `docker compose up -d`.

Public visitors can select and search either downloaded catalogue. Populate both with `docker compose exec web spoolsense-chroma sync --source ofd` and `docker compose exec web spoolsense-chroma sync --source filamentcolors`. Schedule both cache checks hourly with `exec -T`; their daily freshness limit bounds downloads. Run them from the checkout in an account that can run Docker, such as from host cron or a systemd timer. Both database files live in the same persistent volume.

## Enable Bambu Studio project export

Copy Bambu Studio 2.9.2.62's `resources/profiles/BBL` directory to the checkout's `profiles/BBL` directory. Keep its subdirectories and inherited preset files and make them readable by the container. Add `CHROMA_PROFILE_SOURCE=./profiles/BBL` to `.env` and run `docker compose up -d` to mount it read-only. Model previews and recipe downloads also work without Bambu profiles.

## Enable OrcaSlicer project export

Orca export is available without additional profiles or an Orca installation on
the Pi. It creates a portable published 3MF for OrcaSlicer 2.5.3, where the user
applies the color settings to their own printer configuration. No Orca profile
volume or environment variable is required. See [Orca export](orca-export.md)
for the import workflow and validation limits.

## TD1S on the Docker host

The default build includes TD1S dependencies. Set `CHROMA_INSTALL_SCANNER=0`
in the Compose `.env` to omit them. Connect the TD1S to the
Linux Docker host and identify its tty with `udevadm monitor --subsystem-match=tty`.
Put the `devices` and `group_add` entries in a local `compose.override.yaml`, as
shown in the [scanner guide](scanner.md#docker-scanner-setup). Map the
actual tty at the same path inside the container and use the numeric host
group from `stat -c '%g' /dev/ttyACM0`, substituting the detected tty.

```sh
docker compose up -d --build
docker compose exec web python -c 'import serial, td1s; print(serial.VERSION)'
docker compose exec web spoolsense-chroma scanner discover
```

After reconnecting, check the tty path and mapping, then run
`docker compose up -d --force-recreate web`. [Scanner permissions and compatibility](scanner.md)

## Verification and resource limits

The ARM64 image was built and run in a local Linux virtual machine with a 1 GiB
memory limit and two CPU cores. It ran as the unprivileged container user with
one geometry job and two upload slots. Checks covered the 2,258-entry catalogue,
Sunlu searches, swatch selection, preview and conversion downloads through the
browser. A full Grinch upload and conversion retained 678,988 painted leaf
triangles. The observed container memory peak was approximately 279 MiB during
these checks; this is a measured workload, not an upper bound for all files.

Before the 16-slot/reference update, the release-candidate ARM64 image also passed `tools/smoke_container.py` with
networking disabled, a 1 GiB limit and two CPUs. That check used seven physical
slots, Yule–Nielsen prediction, an original demo Orca export and the numbered
swatch ZIP endpoint. Python's reported maximum resident set was 119,248 KiB
(about 116 MiB) for this small workload; it is not total container peak memory.

To repeat after building the image locally:

```sh
docker run --rm -i --network none --memory 1g --cpus 2 \
  -e CHROMA_COMPUTE_JOBS=1 -e CHROMA_UPLOAD_CONCURRENCY=2 \
  -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 \
  spoolsense-chroma:release-check python < tools/smoke_container.py
```

The Compose defaults use one compute job, two upload slots, one BLAS thread,
a 1 GiB memory limit and a two-CPU quota. `CHROMA_MEMORY_LIMIT` and `CHROMA_CPUS`
can override the container limits when the host has capacity. Hitting the memory
limit can restart the container and fail in-flight requests, so monitor usage.
The app does not run a slicer executable or a desktop environment. Large uploads
and additional concurrent visitors need more memory, so keep the supplied
concurrency settings on smaller hosts.

The palette accepts up to 16 physical filaments. More slots increase recipe
search work; physical Pi performance at that capacity has not been measured.

This setup targets 64-bit Raspberry Pi OS. It has not been tested on physical
Raspberry Pi hardware, and the virtual-machine timings are not Pi benchmarks.

## Updating an installer-managed service

Run `spoolsense-chroma-update` as your normal login
user while the printer is idle. [Update and recovery details](native-updates.md).
