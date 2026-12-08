# SpoolSense integration plan

This plan records the integration decisions supplied by the project owner after
checking the scanner and middleware dev branches. All five decisions are
accepted. Chroma now implements the private connection controls, direct RFID
identity, inline/desk capture, reviewed Spoolman writes and deployment profiles.
Klipper requires middleware's versioned companion endpoint; older middleware is
reported unavailable. Basic TD1S captures have been exercised on macOS; full
printer, scanner, RFID and Pi acceptance remains outstanding.
See [setup](scanner.md) and [Spoolman save schema](inventory.md).

## Decision 1 Printer and slot inventory

Chroma selects the inventory provider by printer family. The scanner's last
observed RFID tag is not a source of physical slot assignments.

| Printer family | Provider | Configuration |
| --- | --- | --- |
| Klipper | SpoolSense middleware | One connection per middleware installation/printer; support several connections. |
| Bambu | Home Assistant with ha-bambulab | HA URL, long-lived access token and explicit ordered tray-sensor mappings per printer. |
| Prusa | Out of scope | None planned yet. |

### Klipper inventory

Middleware tracks which spool belongs to each slot. Each installation serves
one printer through its single `moonraker_url`; several printers require several
configured middleware connections in Chroma.

Supported slot models are single toolhead, toolchanger, Bondtech INDX
(`toolhead_stage`), AFC (`afc_stage` / `afc_lane`) and Happy Hare
(`happy_hare_stage`). Preserve the actual tool, lane or gate ordering rather than
compacting occupied entries into a new palette.

The read-only `GET /api/printers` contract from
[middleware #130](https://github.com/SpoolSense/spoolsense_middleware/issues/130)
is implemented on middleware dev by
[PR #133](https://github.com/SpoolSense/spoolsense_middleware/pull/133).
Chroma requires schema version 1 of this endpoint; older middleware does
not provide it. Its schema distinguishes empty and unknown slots,
last-known assignments and verified loaded state, with timestamps and stable
identities. Reading inventory must never trigger scanning, loading, assignment
changes or printer commands.

The companion API can start with `rest_api.enabled: true` independently of
mobile scanning. It defaults to port 5001, listens on `0.0.0.0` and has no
authentication. Enabling only companion access exposes inventory routes only. Treat this connection as
LAN-only and read-only. The existing mobile API includes inventory when mobile scanning is enabled. Do not assume middleware token authentication already exists.

Saved per-tool assignments take precedence. For a confirmed single physical T0,
middleware can use Moonraker's printer-wide active spool when no per-tool value
exists by setting `rest_api.single_toolhead: true` and configuring T0 as a target.
One configured scanner alone does not prove a single-tool printer. Toolhead,
toolchanger and INDX logical assignments remain last-known and cannot identify
an inline measurement automatically. Outage caches preserve spool IDs only for
the same printer and Spoolman catalogue.

Implementation references in the middleware dev branch:

- `middleware/rest_api.py` and `middleware/spoolsense.py::_start_rest_api`.
- `middleware/config.py` (`VALID_ACTIONS`) and `middleware/config.example.*.yaml`.
- `middleware/tracking_store.py` and `middleware/app_state.py` for persisted
  per-slot spool tracking.
- `middleware/afc_status.py`, `toolhead_status.py`, `toolchanger_status.py` and
  `happy_hare.py` for live state.

### Bambu inventory

Middleware handles Klipper/Moonraker and does not supply Bambu AMS state. Read
the tray sensors supplied by [ha-bambulab](https://github.com/greghesp/ha-bambulab)
through Home Assistant's `GET /api/states/<entity_id>` API, authenticated with a
long-lived access token.

Chroma needs settings for the HA URL, token and the ordered sensor entities
belonging to each printer. Keep the token on the Chroma host. Entity names are
installation-specific: explicit mappings establish membership and tray order.
Show unavailable, unknown and stale state instead of substituting a color or
spool. Do not assume tray data inherently contains a resolved Spoolman spool ID;
direct RFID resolution does not by itself establish a tray-to-spool mapping.

References supplied with the decision:

- [SpoolSense Bambu AMS setup](https://spoolsense.org/installation/bambu-ams/).
- Scanner dev branch `homeassistant/blueprints/spoolsense_bambu_dashboard.yaml`
  for tray state synchronization, and `homeassistant/blueprints/spoolsense_bambu_ams.yaml`
  for tray loading. Inventory reads do not invoke the loading workflow.

### Shared Chroma behavior

Provide a printer selector and explicit **Sync Filaments** action. Preserve
provider/connection identity, physical slot order, empty/unresolved positions,
source and freshness. Let users review the palette and retain the selected
snapshot for conversion. Prefer eligible measured values only when their spool
identity is resolved; label fallback colors and unknown TD. Host inventory
connections remain unavailable in public mode. Standalone manual palettes and
optional direct Spoolman inventory remain supported.

Track implementation in [Chroma #35](https://github.com/SpoolSense/spoolsense-chroma/issues/35)
and relevant setup/testing in [#37](https://github.com/SpoolSense/spoolsense-chroma/issues/37).

## Decision 2 RFID spool identity

For optional desk RFID identification, Chroma reads the selected SpoolSense
scanner directly. Prefer MQTT when a broker is configured; poll HTTP when none
is configured. Middleware is not the RFID identity relay. Inline measurements
instead use the mapped slot's verified loaded spool, as specified in decision 4.

Middleware processes only scanners listed in its configuration, and each listed
scanner has a printer action: `toolhead`, `toolhead_stage`, `afc_stage`,
`afc_lane` or `happy_hare_stage`. Those scans load or stage a spool. Unlisted
scanners are ignored by `middleware/mqtt_handler.py::on_message`.
Subscribing directly does not prevent another subscriber from acting on a scan.
Decision 4 below distinguishes intended inline loading from desk measurement.

### MQTT identity

Subscribe to the JSON topic `spoolsense/<device_id>/tag/state` and the reader's
`spoolsense/<device_id>/availability` topic. Both subscriptions must succeed
before Chroma accepts a live tag. The device ID is the scanner's
six-hex-character ID derived from the last six hex digits of its MAC, shown on
its landing page. Store the configured ID privately and use a placeholder in
examples.

Scanner `src/TagStateJson.h` supplies `uid`, `present`, `tag_data_valid`,
`tag_format`, `material_type`, `material_name`, `color`, `manufacturer`,
`remaining_g`, `initial_weight_g`, `spoolman_id` and `blank`. Optional fields
include minimum/maximum print and bed temperatures, `density`, `diameter_mm`,
`filament_length_m` and `weight_source`.

Removal publishes `present=false`, an empty `uid` and `spoolman_id=-1`. Clear
the live reader identity rather than retaining the removed tag as currently
present. Capture approval must remain tied to the spool selected for that
measurement, with explicit review of identity changes.

MQTT must be configured on the scanner. Chroma needs broker host, port and
optional username/password. Filter by the configured device, account for stale
or replayed state and disconnects, and keep credentials on the Chroma host.
Broker failure is distinct from no broker configuration; automatic failure-time
transport switching is not specified by this decision.

### HTTP identity without MQTT

Poll `GET http://<scanner-host>/api/status` about once per second, using port 80
by default and the configured scanner host or its advertised mDNS name.
The status handler in `src/WebServerManager.cpp` supplies `device_id`,
`firmware_version`, `present`, `uid`, `tag_data_valid` and `tag_kind` when a tag
is present. If the scanner has Spoolman configured, its `spoolman` block can
also supply `spool_id`.

The scanner HTTP API has no authentication, tracked in
[scanner #370](https://github.com/SpoolSense/spoolsense_scanner/issues/370).
Treat it as LAN-only; Chroma uses read-only endpoints. Bound polling, handle
unavailable/invalid status and verify the configured device identity.

### Resolve the active Spoolman spool

1. Use the scanner's numeric ID when the operator confirms that the reader
   and Chroma use the same Spoolman instance. The MQTT field is `spoolman_id`
   and the HTTP field is `spoolman.spool_id`. Check that the positive ID belongs
   to an active spool in that instance and that its UID links agree. Confirm
   again when the reader or its endpoint changes, or when Chroma connects to a
   different Spoolman instance.
2. Otherwise fetch a complete active spool list in one bounded response from
   `GET /api/v1/spool?allow_archived=false` and check `X-Total-Count`. Use manual
   selection when the list is incomplete or exceeds the response limit. Never
   match archived spools.
3. Match middleware's `_normalize_uid`: strip quotes, separators and a `0x`
   prefix, then compare lowercase values.
4. Rank native NFC entries in the spool `tags` list first (Spoolman v0.27+,
   `_native_tag_uids`). Consider legacy `extra.nfc_id` only on spools without
   native UID links. Recheck the winning link on the spool detail before use.
5. Show **Unknown spool** and allow manual selection when no spool resolves.
   Do not create spools or link UIDs automatically. Do not guess between
   unresolved ambiguous matches.

The reference implementation is `middleware/spoolman/client.py` on middleware
dev. The two transport payloads need a common presence/identity representation;
their field names are not identical. Scanner host and device ID are configurable
in Chroma, together with the optional broker settings.

Track direct identity and capture association in
[#33](https://github.com/SpoolSense/spoolsense-chroma/issues/33), Spoolman resolution
in [#34](https://github.com/SpoolSense/spoolsense-chroma/issues/34), and setup in
[#37](https://github.com/SpoolSense/spoolsense-chroma/issues/37). This identity
decision does not select a remote measurement write route. Host RFID integration
remains disabled in public mode, and manual spool selection remains available.

## Decision 3 Save approved measurements directly to Spoolman

Chroma writes approved TD1S measurements directly to Spoolman. Middleware is not
in the write path, and [middleware #131](https://github.com/SpoolSense/spoolsense_middleware/issues/131)
is no longer a Chroma dependency. Chroma already owns the measurement data and
has a Spoolman client; Bambu and scanner-only installations must not require
middleware to save. Adding writes to middleware's unauthenticated LAN API is
not part of this design.

### Spool fields and explicit creation consent

Save on the individual spool, not the shared filament record: two physical
spools of one filament can measure differently. Inspect definitions with
`GET /api/v1/field/spool`. If fields are missing, offer to create them through
`POST /api/v1/field/spool/<key>` and explain what will be added. Create them only
after explicit user approval. Validate existing field types and units instead
of overwriting incompatible definitions.

Use a Chroma prefix. Example keys are `chroma_hex`, `chroma_td_mm`, `chroma_lab`,
`chroma_measured_at`, `chroma_source` and `chroma_sample_count`. Final definitions
must document units, null handling and measured-versus-derived Lab provenance;
the implemented definitions are documented in [Spoolman inventory](inventory.md#save-an-approved-measurement-to-spoolman). Preserve the stable local
measurement identity when defining retry/idempotency behavior.

Each extra value is a JSON-encoded string, using the equivalent of
`json.dumps(value)` per key. See middleware dev `middleware/spoolman/client.py`
for the encoding convention. Unknown TD remains unknown, not zero.

### Preserve the full extra map

Older API documentation describes `PATCH /api/v1/spool/<id>` with `extra` as
replacing the map; current Spoolman source merges keys and supports null member
deletion. Chroma sends a complete merged map for compatibility. Always:

1. Read the selected spool and its current extra map.
2. Preserve unrelated existing entries, including `nfc_id`, verbatim.
3. Merge only the approved Chroma values into that map.
4. PATCH the complete merged map and check the result.

Sending only Chroma fields is unsafe on a server that replaces the map.
Scanner dev `src/SpoolmanManager.cpp` demonstrates read–merge–write.
This pattern preserves the read snapshot; it is not an atomic compare-and-swap
against other writers. Implementation must check Spoolman's actual concurrency
capabilities, handle conflicts explicitly and avoid claiming that a preflight
read alone prevents lost concurrent updates. Retries must read current extras
instead of replaying an old map.

Ordinary measurement saving changes no catalogue color or shared filament data.
Overwriting a spool's or filament's catalogue color would require a separate
explicit request. A save triggers no RFID/tag write, printer/scanner command,
assignment or load.

### Local retention and remote outcome

Keep the approved measurement locally when Spoolman is offline, the spool is
missing, fields are missing or incompatible, or a write conflict occurs. Show
the remote error and allow retry. Separate local approval from remote success;
an uncertain network result must not be reported as confirmed success. Field
creation failures and other partial progress must be visible. Repeated saves of
the same measurement must not create duplicates, including a retry after a
timeout when the server may already have applied the first write.

Track direct writes in [#34](https://github.com/SpoolSense/spoolsense-chroma/issues/34)
and provenance/local persistence in [#32](https://github.com/SpoolSense/spoolsense-chroma/issues/32).
The implementation separates local approval from explicit remote review, field
creation consent and verified remote status. Middleware is not in the write path.

## Decision 4 Inline and desk TD1S workflows

The SpoolSense RFID scanner and TD1S are separate devices. Chroma supports an
inline TD1S in the filament path and a desk TD1S used for samples outside that
path. Each has a different source of spool identity. In either workflow Chroma
saves only approved measurement data through decision 3; it sends no printer,
load, stage, assignment or tag-write command.

### Inline TD1S

1. The user scans the spool on the printer's scanner as usual, then loads it.
   Middleware's load, stage or gate-binding effect is intended in this workflow.
2. The filament passes through the inline TD1S and is measured.
3. Chroma uses the spool assigned to the specific slot that TD1S feeds. Configure
   each inline TD1S with one printer connection and physical toolhead/lane/gate
   mapping. Resolve inventory through decision 1; for Klipper this is middleware
   #130's printer/assignment API.
4. Use only a **loaded/verified** spool for that slot. A `toolhead_stage` or
   `afc_stage` candidate waiting to be loaded is not yet the filament in the
   slot. Do not substitute the scanner's last tag or treat a last-known,
   unknown, empty or unverified assignment as a verified loaded spool.
5. Show the mapped printer, slot and resolved spool during approval. The user
   confirms before saving. Pin the identity for the capture and revalidate if
   the mapping/assignment changes; never silently relabel an existing capture.

If the inventory provider cannot supply a resolved, verified loaded spool,
automatic inline association must remain unavailable for that state. Retain
the reading for explicit review rather than guessing its owner. Bambu remains
an HA inventory provider; a tray color alone does not establish a verified
Spoolman spool identity.

### Desk TD1S

The default is to select a spool from Chroma's Spoolman list, using name,
material, color or ID. No RFID scanner or printer interaction is needed to
identify it. The user measures a sample, reviews the spool and reading, then
approves the save.

Optionally use a separate SpoolSense scanner beside the desk TD1S that is **not
listed in middleware configuration**. Middleware ignores unlisted readers, so
their scans do not trigger its printer actions. Chroma reads that reader using
decision 2. Do not instruct desk users to scan on the printer-bound reader;
that reader would trigger loading/staging/gate binding when no load is intended.

The separate reader is not an identify-only device. Its normal firmware may
apply a pending filament deduction to the tag (`src/ApplicationManager.cpp`),
and, if Spoolman is configured, sync the tag to Spoolman
(`src/SpoolmanManager.cpp`). Those are existing SpoolSense scanner behaviors,
not writes requested by Chroma. Document them in setup and do not claim that
all external state remains untouched merely because Chroma only reads identity.
An identify-only scanner setting that skips both actions is optional future
work, not an existing capability or a requirement for this integration.

### Acceptance and ownership

Track both workflows and identity pinning in
[#33](https://github.com/SpoolSense/spoolsense-chroma/issues/33), verified slot
state in [#35](https://github.com/SpoolSense/spoolsense-chroma/issues/35) and
[middleware #130](https://github.com/SpoolSense/spoolsense_middleware/issues/130),
and setup/physical checks in [#37](https://github.com/SpoolSense/spoolsense-chroma/issues/37).
Tests must cover staged-to-loaded transitions, invalid device/slot mappings,
spool changes during capture, disconnected inventory, manual desk selection
without RFID, and the optional desk reader's identity flow. Verify that Chroma
issues no printer or tag command; distinguish this from intended external
loading actions and scanner-owned tag/sync behavior.

## Decision 5 Printer Pi or separate Docker host

Support both native installation on the printer's Raspberry Pi and Docker
Compose on a separate host. The TD1S must be connected by USB to the host running
Chroma, or explicitly exposed to its container. Network access to a printer Pi
does not automatically provide access to USB devices plugged into that Pi.

### Native service on the printer Pi

Use uv beside Klipper, Moonraker and middleware. Chroma requires Python >=3.12;
the system Python 3.11 on Raspberry Pi OS Bookworm is insufficient. Run
`uv sync --locked --python 3.12` to obtain the required managed Python and a
separate Chroma virtualenv. Do not replace the system Python or share middleware's
virtualenv; middleware still supports Python 3.9.

Provide a systemd unit and installation steps using a dedicated service account,
explicit working/data directories and the Chroma virtualenv. The service should
follow the same installation approach as middleware's `spoolsense.service`,
without modifying printer services or their environments.

The **printer Pi profile** must reserve Chroma only one CPU worth of compute
capacity and use:

```ini
CHROMA_COMPUTE_JOBS=1
CHROMA_UPLOAD_CONCURRENCY=1
OPENBLAS_NUM_THREADS=1
OMP_NUM_THREADS=1
```

Run it at low priority with systemd `Nice=10` or higher. Document and verify the
CPU allocation or quota used for the one-CPU budget; nice level alone is not a
CPU limit. A cgroup `CPUQuota` can enforce a CPU-time ceiling. These controls
reduce contention, but do not prove that arbitrary large conversions are safe
during printing. Klipper needs steady CPU time, and heavy conversion workloads
can cause timing errors on a shared Pi. Physical validation must be controlled,
not an unannounced stress test during an active print.

Chroma's default port 8000 is distinct from the usual Moonraker port 7125,
middleware REST port 5001 and Mainsail/Fluidd port 80. Check for local overrides
when installing rather than assuming ports are always free.

Plug TD1S directly into the Pi. Install with
`uv sync --locked --python 3.12 --extra scanner` and give the service user access
to the actual serial device, normally through the `dialout` group. Document
service restart and unplug/reconnect behavior.

### Docker Compose on a separate host

The base Docker image omits scanner dependencies. Set
`CHROMA_INSTALL_SCANNER=1` to include `biqu-td1s` and `pyserial`, and
`CHROMA_INSTALL_RFID=1` to include optional MQTT support. Verify the resulting runtime dependencies;
merely exposing a USB device is insufficient.

Add a commented optional Compose device example such as
`devices: ["/dev/ttyACM0:/dev/ttyACM0"]`. Document how to find the actual device
node and grant its numeric host serial group to the non-root container user.
The example path is not a guarantee of a device's name. Document reconnect and
hotplug limits without requiring privileged containers. Linux device mapping
does not imply native USB passthrough through desktop Docker's VM.

The `python:3.12-slim-bookworm` base supports multiple architectures, including
arm64. Verify Chroma's complete image and dependencies on the intended host;
prior ARM64 VM checks are not physical Pi or USB validation.

Keep Compose bound to the host loopback interface by default:
`CHROMA_BIND=127.0.0.1` with
`CHROMA_ALLOWED_HOSTS=localhost,127.0.0.1,[::1]`. To expose it deliberately to the
LAN, set `CHROMA_BIND` and include the chosen host name/IP in
`CHROMA_ALLOWED_HOSTS`. Keep application data and private connection settings in
persistent storage. HTTPS proxy trust handling is implemented; see
[deployment instructions](deployment.md#https-reverse-proxy).

### Access control for both deployments

Chroma has no login. Any client that can reach the service can use its available
functions; non-public mode holds shared Spoolman settings and supports
explicitly approved measurement writes. Document the capabilities accurately for the installed version.

Keep localhost binding as the default and LAN exposure an explicit operator
choice. Allowed-host checks do not authenticate users. Public mode disables
host integrations and is not a substitute for authentication. Keep secrets and
real device identifiers out of tracked examples.

The systemd unit, printer-Pi resource profile, optional scanner build and USB
examples are implemented. Physical Pi and USB deployment acceptance remains in
[#37](https://github.com/SpoolSense/spoolsense-chroma/issues/37). Follow
[Start here](start-here.md) for installation.

## Accepted decision summary

| Decision | Topic | Status |
| --- | --- | --- |
| 1 | Printer inventory | Klipper through one middleware connection per printer; Bambu through Home Assistant. |
| 2 | Desk RFID identity | Direct scanner MQTT, or HTTP polling without a broker. |
| 3 | Measurement saves | Direct to individual Spoolman spool extras with approval, field consent and safe retry behavior. |
| 4 | Measurement workflows | Inline verified-slot identity; desk manual selection or a separate unlisted RFID reader. |
| 5 | Deployment | Native uv/systemd with printer-Pi resource limits, or separate Docker host with explicit USB access. |

Earlier middleware measurement-write and shared-filament-save proposals are
superseded for Chroma. All five design decisions are recorded. Implementation and review changes are
tracked in their pull requests; physical acceptance remains in the linked issues.
