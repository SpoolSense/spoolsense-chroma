# Spoolman inventory

Private Chroma instances can select physical Spoolman spools, identify a desk
spool through a separate SpoolSense RFID reader, and save approved TD1S readings
to individual spool fields. **Integrations** configures printer connections,
RFID and inline device mappings. Host integrations are disabled in public mode.
See the accepted [integration plan](integration-plan.md).

Printer inventory uses one middleware connection per Klipper printer and ordered
Home Assistant tray entities for Bambu. Klipper needs middleware's versioned
read-only inventory endpoint; older installations report it unavailable. Slot
positions are retained, including empty and unresolved positions. Automatic
palette import requires a usable color at each occupied leading position.
Known empty positions after the last occupied slot can be omitted without
changing slot numbers. Empty or unresolved positions between occupied slots
require manual palette configuration. Bambu tray colors are fallback estimates, not measured
values or proof of a specific Spoolman spool identity.

Desk measurements default to choosing a spool manually. Optional desk RFID uses
a scanner that is **not** listed in middleware's printer configuration. Inline
TD1S measurements instead require the mapped slot's verified loaded spool;
staged or last-known assignments cannot identify the sample.

For desk RFID lookup by UID, Chroma reads the complete active spool list in one
bounded response. Native UID links take precedence over legacy `extra.nfc_id`
links, which qualify only on spools without native UID links. Use the manual
picker if the inventory response is incomplete or several spools share the
highest-priority match. [Desk reader setup](scanner.md#integration-combinations)

## Connect Spoolman

1. Open **Spoolman** in the workbench. Enter the **Spoolman URL** reachable from
   the Chroma server or container, for example `https://inventory.example.invalid`.
   The URL may end in `/api/v1`.
2. If your reverse proxy requires bearer authentication, enter the credential
   in **Bearer token (optional)**. The dialog shows whether a token is configured
   and leaves the password field blank. A blank field keeps the configured token
   for the same URL. To remove it, select **Clear configured token**. Changing the
   URL clears the previous token unless you enter a replacement token.
3. Choose **Test connection** to check the draft. Chroma checks Spoolman's health
   and whether it can list spools. The test leaves the active settings in place.
4. Choose **Save settings** to apply the draft immediately. You can save while
   Spoolman is offline. To disconnect, clear the URL and save. The disconnection
   persists across restarts.

### Settings storage

The connection is shared across the Chroma instance. Use local mode with
trusted operators. The default CLI and Compose deployments use one server
process, which applies saved changes without a restart.

Chroma saves the URL and optional token beside `CHROMA_DB` in a JSON file named
after the database file, for example `data/colors.sqlite3.inventory-settings.json`.
On POSIX systems only the file owner has read and write permissions (`0600`).
Git ignores the settings file. In the supplied Compose stack it stays in the
same data volume as the database.

Set `CHROMA_SPOOLMAN_URL` and optional `CHROMA_SPOOLMAN_TOKEN` in the service
environment to provide defaults. Saved settings take precedence, including a
saved disconnection. For Compose, pass environment defaults and any optical
field mappings to the `web` service using a local override.

## Select and measure a spool

1. Open the palette slot you want to fill and choose **Choose from Spoolman**.
2. Search by filament name, `id:17` for an exact spool ID, or `#RRGGBB` for an
   exact catalog color, and optionally filter by brand or material. The
   list excludes archived spools. Use the spool ID and remaining weight to
   distinguish spools of the same filament.
3. Select a spool to fill the editor. Check its identity and color source. If
   the spool has no usable color, measure it or enter a hex value before applying
   it to the palette.
4. To measure, choose **Measure filament** and verify the displayed spool and
   filament IDs. Chroma checks that the spool still exists before starting the
   capture. Review the result, then choose **Save measurement and use color**
   to approve a stable reading. Choose **Use filament** to apply the editor's
   values to the slot. [TD1S setup and capture](scanner.md)

Approval stores the reading under the selected spool's identity in the base
`CHROMA_DB` file and records both external IDs. Chroma namespaces the identity
by Spoolman service URL. Changing the URL can change the namespace used to look
up earlier readings. Simulated captures use their own namespace.
[Local measurement storage and export](measurements.md)

## Color and TD sources

Chroma uses the newest eligible local spool reading when one exists. It then
checks for an explicitly shared local filament reading. Otherwise it uses a
mapped Spoolman optical hex or the filament's catalogue color. Each local reading
supplies its own color and transmission distance (TD). Without a local reading,
Chroma can use mapped Spoolman TD with the selected hex. The current model
carries TD in millimeters as metadata.

Optional server environment settings map existing Spoolman custom fields for reads.

| Environment variable | Matching Spoolman field |
| --- | --- |
| `CHROMA_SPOOLMAN_SPOOL_HEX_FIELD` | Spool text field containing a six-digit RGB hex |
| `CHROMA_SPOOLMAN_FILAMENT_HEX_FIELD` | Filament text field containing a six-digit RGB hex |
| `CHROMA_SPOOLMAN_SPOOL_TD_FIELD` | Spool number field containing TD in millimeters |
| `CHROMA_SPOOLMAN_FILAMENT_TD_FIELD` | Filament number field containing TD in millimeters |

Set each variable to the corresponding field key from your instance. Chroma
checks the definitions before reading values. A TD field can be an integer or
float with unit `mm` or an empty unit. A valid spool field takes precedence over
the equivalent filament field. The picker reports missing definitions and
invalid values. Spoolman hex provides a screen color estimate.

## Save an approved measurement to Spoolman

1. Select a Spoolman spool before capturing and approve the stable TD1S reading
   locally with **Save measurement and use color**.
2. Open **Integrations**, then **Approved Spoolman measurements**. Choose
   **Review and save to Spoolman** for the reading.
3. Verify the target spool and new values. If field definitions are missing,
   review the list and explicitly select the checkbox to create them.
4. Choose **Save to this spool**. A confirmed save is verified by reading the
   spool back. Errors keep the approved reading locally; prepare a fresh review
   before retrying. Previously saved measurement IDs are recognized on retry.

Only stable raw-filament TD1S records with a matching Spoolman namespace, spool
and filament are eligible. Simulated captures cannot be published to real spools.
Local ledger imports are explicit operator approvals; their provenance labels
are not a cryptographic hardware attestation. Catalog color and shared filament
records are unchanged. Chroma sends no printer or tag command.

| Spool field | Type | Meaning |
| --- | --- | --- |
| `chroma_measurement_id` | text | Stable local UUID for retry reconciliation |
| `chroma_hex` | text | RGB color, including `#` |
| `chroma_td_mm` | float, mm | Transmission distance |
| `chroma_lab` | text | JSON array of Lab coordinates |
| `chroma_lab_provenance` | text | `measured` or `derived` |
| `chroma_measured_at` | datetime | UTC capture time |
| `chroma_source` | text | Measurement source; corrected readings append `;chroma-calibration:<profile-id>` |
| `chroma_sample_count` | integer | Accepted samples |

Each extra value is a JSON-encoded string; the Lab text contains an encoded
array. Unknown optional values clear an older Chroma value rather than retaining
its stale measurement. Field type/unit conflicts stop saving.

Chroma rereads the full extra map, merges only its own keys, sends the complete
map, and verifies the result. Existing unrelated values such as `nfc_id` are
preserved. Current Spoolman source merges keys despite its older API description
claiming replacement. Chroma handles both by sending the full merged map. Writes
are serialized within this Chroma process, with preflight and read-back conflict
checks. Spoolman has no conditional PATCH, so an external write between checks
can still race; this is not atomic compare-and-swap. Avoid simultaneous editors
for the same spool. A timeout or incomplete verification is shown as uncertain,
never confirmed success. Field creation can partially succeed before a failure;
retry checks existing definitions again.

See [measurement storage](measurements.md) and [decision 3](integration-plan.md#decision-3-save-approved-measurements-directly-to-spoolman).
