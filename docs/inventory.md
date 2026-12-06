# Spoolman inventory

In local mode, Chroma can read physical spools from one configured Spoolman
instance. Use those spools in a palette and save approved TD1S readings against
their identities in Chroma's local measurement ledger. Inventory access is
disabled in public mode.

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
2. Search by filament name and optionally filter by brand or material. The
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

## Remote write support

Chroma uses read-only Spoolman requests. Capture approval writes to the local
ledger. Remote optical updates and shared-filament writes depend on an agreed
middleware API and field contract. RFID identification and printer assignment
sync are tracked separately. [Chroma #34](https://github.com/SpoolSense/spoolsense-chroma/issues/34) · [Middleware #131](https://github.com/SpoolSense/spoolsense_middleware/issues/131)
