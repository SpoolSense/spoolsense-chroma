# Spoolman inventory

In local mode, Chroma can read physical spools from one configured Spoolman
instance. Use those spools in a palette and save approved TD1S readings against
their identities in Chroma's local measurement ledger. Inventory access is
disabled in public mode.

## Connect Spoolman

Set `CHROMA_SPOOLMAN_URL` to the Spoolman service URL on the machine running
Chroma and restart Chroma. Use a URL reachable from that machine or container.
The URL may end in `/api/v1`.

```sh
CHROMA_SPOOLMAN_URL=https://inventory.example.invalid uv run spoolsense-chroma
```

If a reverse proxy requires a bearer token, set `CHROMA_SPOOLMAN_TOKEN` in the
Chroma service environment. Chroma sends it from the server and keeps it out of
the browser. To use the supplied Docker Compose stack, pass these settings to the
`web` service's environment with a local Compose override.

Open **Spoolman** in the workbench and choose **Test connection**. The check
reads Spoolman's health and one inventory page, so it also checks whether the
server can list spools. Use the reported message to check the configured URL,
network connection or proxy credentials.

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

Optional settings map existing Spoolman custom fields for reads.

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
