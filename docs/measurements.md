# Local optical measurements

Chroma stores approved measurements separately from synchronized catalogues and
legacy manual swatches. The ledger supports local import, export and selection.
TD1S capture can save an approved reading against a local spool label or a spool
selected from a configured Spoolman inventory.
[TD1S workflow](scanner.md) · [Spoolman inventory](inventory.md)

The ledger lives in the base `CHROMA_DB` file (default `data/colors.sqlite3`),
regardless of the selected catalogue. Use the same `--db` with every command.
Opening an older database upgrades its schema to version 2 in one transaction,
preserving catalogue data and existing manual overrides. Catalogue refreshes
never modify measurement records. Public catalogue endpoints do not expose them.

When a Chroma device correction is selected, the approved record retains the
original aggregate in `raw_data.device_reported`, the applied profile in
`raw_data.device_calibration`, and the original samples. Saved correction profiles
live separately in `<database filename>.device-calibration.sqlite3`. Back up that
sidecar too; exporting the measurement ledger is not a backup of every saved
profile. [Device correction](td1s-calibration.md)

HueForge library export import is planned in
[issue #53](https://github.com/SpoolSense/spoolsense-chroma/issues/53). The JSON
import below accepts Chroma measurement bundles, not arbitrary HueForge exports.

## Import, export and select

Importing is an explicit local approval action. Review the file before import.
The source/device labels record supplied provenance; they do not independently
verify that hardware produced the reading.

```sh
spoolsense-chroma measurements import readings.json --db data/colors.sqlite3
spoolsense-chroma measurements export --db data/colors.sqlite3 --output backup.json
spoolsense-chroma measurements resolve --db data/colors.sqlite3 --spool local:sample-a
```

Export without `--output` writes JSON to stdout. An existing output file is never
overwritten. Missing-database export returns an empty bundle without creating a
database. Imports are atomic: an identical UUID/content replay is skipped; a
UUID with different contents rejects the entire batch. New observations need
new UUIDs. Import and export use the same versioned format. These are local file
operations; large ledgers must fit in host memory.

Example bundle, using an illustrative sample identity and color:

```json
{
  "schema_version": 1,
  "measurements": [
    {
      "id": "6c4cd9ba-df28-477b-9fd4-d67bcf0fc00a",
      "scope": "spool",
      "scope_id": "local:sample-a",
      "hex": "#808080",
      "lab": null,
      "lab_provenance": null,
      "td_mm": null,
      "source": "manual",
      "device": null,
      "sample_type": "raw_filament",
      "measured_at": "2026-12-06T12:00:00Z",
      "sample_count": 1,
      "stability": "unknown"
    }
  ]
}
```

| Field | Meaning and validation |
| --- | --- |
| `id` | Stable UUID; required on import. New Python `Measurement` objects can generate one. |
| `scope`, `scope_id` | `spool`, `batch`, or explicitly shared `filament`; namespaced identity such as `local:sample-a` or `inventory-a:spool:17`. Use a distinct inventory namespace for each installation. |
| `hex` | Six sRGB digits, normalized to uppercase `#RRGGBB`. |
| `lab`, `lab_provenance` | Both null, or three finite D65/2° coordinates with `measured` or `derived`. L* is 0–100. Derived values must match conversion from hex, allowing rounding to integers. |
| `td_mm` | Finite nonnegative transmission distance in millimeters. Null means unknown; zero remains an explicit zero. |
| `source`, `device` | Required source and optional device label; no fixed scanner dependency. |
| `sample_type` | `raw_filament` or `printed_sample`. |
| `measured_at` | Timestamp with timezone, normalized to UTC with microsecond precision. |
| `sample_count`, `stability` | Optional positive integer count; `stable`, `unstable` or `unknown`. Capturing drivers determine stability; storing it does not validate a capture. |
| `raw_data` | Optional JSON, limited to 64 KiB per observation. |
| `external_spool_id`, `external_filament_id` | Optional external IDs. Capture for a selected Spoolman spool records both IDs. Scoped selection uses `scope_id` to avoid collisions. |

## Selection and prediction

Pass known identities explicitly, for example:

```sh
spoolsense-chroma measurements resolve \
  --spool inventory-a:spool:17 \
  --batch inventory-a:batch:example \
  --filament inventory-a:filament:23
```

Selection prefers spool, then batch, then shared filament. Within the most
specific available scope, the newest timestamp wins; UUID breaks ties
deterministically. Unstable readings are excluded. Unknown stability is retained
as unknown and remains eligible for manually approved measurements. Normal
selection only considers raw filament; Python callers must explicitly request
`sample_type="printed_sample"` when selecting a printed sample.

`resolve` returns the complete selected `measurement` and `palette_values`, or
null for both. Missing measurements leave catalogue fallback to the caller. A
selected record supplies its own complete color/TD values: unknown TD is not
filled from an older or broader record. Measurements do not silently replace
catalogue colors or apply themselves to a browser palette.

The palette values can be combined with a filament's `name`, `manufacturer` and
`material` for the normal solve/convert/swatches APIs. Those inputs accept
`lab_provenance` and `td_mm`. Measured Lab is used directly; derived Lab uses the
canonical hex conversion and remains labeled as an estimate. TD is carried as
metadata and does not alter the mixing model. Test-swatch JSON retains both
fields. For compatibility, older API callers supplying Lab without provenance
continue to mean measured Lab.

Saving a hex-derived reading through the legacy manual catalogue stores the hex
and TD without mislabeling its Lab as measured. Use the measurement ledger when
the timestamp, scope, raw data and capture provenance must be retained.

## Spoolman save contract status

Approved stable raw-filament TD1S measurements can be published directly to the
individual Spoolman spool through **Integrations**. The local UUID, namespaced
spool identity and filament ID pin the target. Missing field creation requires
explicit consent. Remote status and errors persist separately from the immutable
approved record; failures leave it available for retry after a restart.

Shared filament/batch records do not authorize remote filament edits. The
operator's configured optical read mappings remain supported. Read-merge-write
and verification preserve unrelated extras but cannot eliminate races with
external writers because Spoolman does not expose conditional PATCH.
[Field schema and save steps](inventory.md#save-an-approved-measurement-to-spoolman)
