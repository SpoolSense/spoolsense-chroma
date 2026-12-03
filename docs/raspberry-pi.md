# Self-host on a Raspberry Pi

Use a Raspberry Pi 4 or 5 running [64-bit Raspberry Pi OS](https://www.raspberrypi.com/documentation/computers/os.html) with [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/debian/). On the Pi, `uname -m` should report `aarch64`. Compose builds the same app from this checkout using the locked dependencies and a Python 3.12 Linux image.

## Start the app

From the checkout on the Pi, run these commands.

```sh
docker compose up -d --build
docker compose exec web spoolsense-chroma sync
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

## Verification and resource limits

The ARM64 image was built and run in a local Linux virtual machine with a 1 GiB
memory limit and two CPU cores. It ran as the unprivileged container user with
one geometry job and two upload slots. Checks covered the 2,258-entry catalogue,
Sunlu searches, swatch selection, preview and conversion downloads through the
browser. A full Grinch upload and conversion retained 678,988 painted leaf
triangles. The observed container memory peak was approximately 279 MiB during
these checks; this is a measured workload, not an upper bound for all files.

The Compose defaults use one compute job, two upload slots and one BLAS thread.
The app does not run a slicer executable or a desktop environment. Large uploads
and additional concurrent visitors need more memory, so keep the supplied
concurrency settings on smaller hosts.

This setup targets 64-bit Raspberry Pi OS. It has not been tested on physical
Raspberry Pi hardware, and the virtual-machine timings are not Pi benchmarks.
