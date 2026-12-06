# Self-host on a Raspberry Pi

Use a Raspberry Pi 4 or 5 running [64-bit Raspberry Pi OS](https://www.raspberrypi.com/documentation/computers/os.html) with [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/debian/). On the Pi, `uname -m` should report `aarch64`. Compose builds the same app from this checkout using the locked dependencies and a Python 3.12 Linux image.

## Start the app

From the checkout on the Pi, run these commands.

```sh
docker compose up -d --build
docker compose exec web spoolsense-chroma sync --source ofd
```

The default address is `http://127.0.0.1:8000` on the Pi. To open it from another computer without exposing a port on the Pi's network, forward port 8000 over SSH.

```sh
ssh -L 8000:127.0.0.1:8000 pi-user@chroma.example.com
```

Substitute your Pi username and hostname, then open `http://localhost:8000` in your browser. The catalogue and manual measurements use the `catalogue` Docker volume. `docker compose down` preserves the volume. Removing it deletes the database.

## Access from the local network or the internet

For LAN access, add these settings to a local `.env` next to `compose.yaml`. Replace `chroma.example.com` with the Pi's actual LAN hostname or IP address. Use that same hostname or IP in the browser with port 8000.

```dotenv
CHROMA_BIND=0.0.0.0
CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,chroma.example.com
```

Local mode permits catalogue changes from clients that can reach the service. Use it on a trusted network. For internet access, keep the loopback binding, set `CHROMA_PUBLIC=1`, and put an HTTPS reverse proxy on the Pi in front of the published port. Include the public domain in `CHROMA_ALLOWED_HOSTS` and preserve the incoming Host header in the proxy. See [hosting guidance](deployment.md) for upload limits and other proxy settings. Apply settings with `docker compose up -d`.

Public visitors can select and search either downloaded catalogue. Populate both with `docker compose exec web spoolsense-chroma sync --source ofd` and `docker compose exec web spoolsense-chroma sync --source filamentcolors`. For daily refreshes, schedule both commands with `exec -T` from the checkout in an account that can run Docker, such as from host cron or a systemd timer. Both database files live in the same persistent volume.

## Enable Bambu Studio project export

Copy Bambu Studio 2.9.2.62's `resources/profiles/BBL` directory to the checkout's `profiles/BBL` directory. Keep its subdirectories and inherited preset files and make them readable by the container. Add `CHROMA_PROFILE_SOURCE=./profiles/BBL` to `.env` and run `docker compose up -d` to mount it read-only. Model previews and recipe downloads also work without Bambu profiles.

## Enable OrcaSlicer project export

Orca export is available without additional profiles or an Orca installation on
the Pi. It creates a portable published 3MF for OrcaSlicer 2.5.3, where the user
applies the color settings to their own printer configuration. No Orca profile
volume or environment variable is required. See [Orca export](orca-export.md)
for the import workflow and validation limits.

## TD1S scanner

Use the [native scanner setup](scanner.md) for initial USB testing. The default
image and Compose configuration do not install scanner dependencies or map USB
devices. Linux permissions, device mapping and hotplug require separate hardware
checks; the scanner guide describes these limits.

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
