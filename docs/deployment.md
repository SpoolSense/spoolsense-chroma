# Running Chroma as a service

Uploaded projects may declare at most 256 source filament palette entries,
including unused entries. This input limit is separate from the workbench's
16 physical filament slots. Excessive palettes are rejected before their
entries are expanded into conversion mappings.

For the first installation, follow [Start here](start-here.md). It covers a
printer Pi, native Mac installation and Docker on a local computer or server.
This guide covers access,
catalogue maintenance and optional public hosting.

Use the native service on a printer Pi or Linux host, the [Mac installer](macos.md),
or Docker Compose. These setups bind to localhost by default. Chroma has no login. Any
client that can reach a local-mode instance can use its shared settings and
available catalogue, inventory and scanner functions. The host allowlist
checks the HTTP Host header. [Install on the Pi or a separate host](raspberry-pi.md)

## Optional Internet access

Chroma does not provide a hosted public service. The following settings are for
operators who choose to expose their own instance to visitors.

Set `CHROMA_PUBLIC=1` for a public instance. Public mode disables host
integrations and protects the private manual filament catalogue. Model files are
request-scoped: preview bytes are held in memory, and temporary multipart files
are closed after conversion. Returned files are sent in response bodies,
not stored in a public directory. Do not add request-body logging at the proxy.
Visitors can preview models, plan recipes and convert files. They can read synced
catalogue swatches, but cannot read private manual entries, change the shared
catalogue or start a refresh. Palettes stay in each visitor's browser; uploaded
models and visitor palettes are not added to a shared database.

The default local catalogue is `data/colors.sqlite3`; set `CHROMA_DB` to choose
another path. Installer-managed data locations are listed in the setup guides.

## HTTPS reverse proxy

Keep the backend on loopback for a proxy running on the host. Set
`CHROMA_ALLOWED_HOSTS` to the public domain names as a comma-separated list. Set
the proxy to preserve the incoming `Host` and to overwrite forwarded headers
with the scheme and client address it observes. Chroma compares browser POST
origins against the request scheme and Host.

Uvicorn trusts a native host proxy connecting over loopback by default. For a
native proxy connection from another address, send a proxy request before
enabling trust and inspect its peer in `sudo journalctl -u spoolsense-chroma.service -n 30`.
With Docker port publishing, a host proxy's connection can arrive from the Docker bridge
gateway. With a proxy running as a container, Chroma sees the proxy container's
peer address. Send a request through the proxy before enabling trust, and check
the peer in `docker compose logs web`. For a host proxy, the following command
shows the gateway address to compare with the log.

```sh
docker inspect --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}' "$(docker compose ps -q web)"
```

In the Compose `.env` or the native service environment, set `FORWARDED_ALLOW_IPS`
to the observed trusted peer IP. Use a comma-separated list if there are
multiple proxies. Keep the proxy's address stable or update the setting after
network changes. Keep the backend port inaccessible to clients that could
reach it through the same trusted peer address. Use only the proxy's address
or a network reserved for trusted proxies. [Uvicorn proxy settings](https://uvicorn.dev/settings/#http)

Apply the Compose change with `docker compose up -d`. If a browser can load the
page but receives 403 on model uploads, verify the original Host and the
trusted `X-Forwarded-Proto: https` header. Through the external HTTPS address,
open the workbench, upload a model and verify its preview, solve its color
recipes, and download the converted 3MF.

Set the proxy's request-body limit slightly above
64 MiB to accommodate multipart overhead, and enforce request-rate and connection
limits. `CHROMA_UPLOAD_CONCURRENCY` limits POST requests in body buffering per
process. It defaults to one in the printer-Pi service, two in Compose, and
four when running Chroma directly without an override. Requests above the
configured limit receive HTTP 503 before their bodies are read. Buffering,
multipart parsing and conversion can hold several copies of an upload plus its
expanded geometry; the 64 MiB upload limit is not a per-job memory budget. Set a request
timeout appropriate for the host, and run the application
under a supervisor with a memory limit and process restart policy. Avoid adding
workers without budgeting for two simultaneous geometry jobs per worker. This
application uses a bounded in-process thread pool rather than an isolated job queue.

The frontend assets are included in the Python package. There are no external
JavaScript, font, analytics or model-rendering services. The catalogue credit
links to the selected data provider; clicking it leaves the application. Catalogue
refreshes contact the provider from the server, while searches use SQLite.

## Catalogue maintenance

Run `spoolsense-chroma sync --source ofd` and
`spoolsense-chroma sync --source filamentcolors` once after installation. Schedule hourly cache checks as the user that owns
the database; the 24-hour freshness limit still bounds actual downloads. A task
run exactly once daily can miss its refresh if the previous fetch finished
slightly later. A host cron entry can use absolute paths:

```cron
0 * * * * /path/to/project/.venv/bin/spoolsense-chroma sync --source ofd --db /path/to/data/colors.sqlite3 >> /path/to/catalogue-sync.log 2>&1
15 * * * * /path/to/project/.venv/bin/spoolsense-chroma sync --source filamentcolors --db /path/to/data/colors.sqlite3 >> /path/to/catalogue-sync.log 2>&1
```

The regular command respects the 24-hour cache and failure cooldown. Failed
refreshes leave the previous data available. A database lease prevents overlapping
refreshes by web and CLI processes. Local instances also have a download button;
public instances expose only source swatches and rely on the operator's schedule.
Public clients can select either database but cannot read manual records or
override values, or start a sync. Both database files must be on persistent
storage. See [catalogue sources](catalogue-sources.md).

The printer-Pi service limits compute jobs and concurrent uploads to one each,
with a one-CPU quota. The supplied Compose configuration defaults to one compute
job, two concurrent uploads and a two-CPU quota. The environment limits apply
per process. [Resource controls and verification](raspberry-pi.md)

For Bambu conversion downloads, provision the official Bambu Studio 2.9.2.62
`resources/profiles/BBL` directory as a read-only asset and set
`CHROMA_BAMBU_PROFILES` to its location. Preserve the complete directory hierarchy
because printer, process and filament presets inherit other profiles. The app
does not download or redistribute that bundle. `/api/config` exposes whether it
is available, and the frontend disables the Bambu target if it is missing. The runtime
converts archives directly in Python; Studio is used only for offline validation.

Orca export creates a portable published 3MF and requires no printer profile
bundle on the server. The recipient applies its color settings in OrcaSlicer
2.5.3 using their own printer, nozzle and process configuration. The browser
distinguishes this portable target from the printer-specific Bambu target.
See [Orca export](orca-export.md). Neither slicer executable is needed on the
server: slicing remains a desktop step after downloading the converted project.

## Before treating this as a production converter

- Verify the target slicer version and installed profile bundle used for exports.
- Check conversion with representative painted and multipart models and physical
  test prints. The current layer-mixing prediction is experimental.
- Add operational monitoring, resource isolation and abuse controls appropriate
  to the traffic volume. Upload size limits alone are not rate limiting.
- Include the GPL-3.0-only application license and third-party notices when
  distributing the application. Check any additional profile resources distributed
  with the deployment. Third-party test models are not bundled.

The public mode is a deployment option, not a claim that a site has been deployed.
