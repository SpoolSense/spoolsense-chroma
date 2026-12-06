# Filament database selection

Open Filament Database (OFD) is the browser default for product coverage.
FilamentColors.xyz remains selectable for physical swatches with measured Lab.
These sources serve different purposes: a manufacturer's catalogue hex value
does not establish the color of a printed sample, and neither source calibrates
Chroma's experimental mixing model.

## Comparison checked December 3, 2026

| Source | Coverage observed | Color information | Decision |
| --- | --- | --- | --- |
| [Open Filament Database](https://api.openfilamentdatabase.org/) | December 2 export: 186 brands, 16,023 variant UUIDs; 14,650 imported after multicolor exclusions | Catalogue hex; 338 imported transmission distances; no imported measured Lab | Default for finding products |
| [FilamentColors.xyz](https://filamentcolors.xyz/) | Cached snapshot: 2,258 swatches, 1,250 with Lab | Physical swatches; Lab retained only when supplied | Selectable for measured color data |
| [SpoolmanDB](https://github.com/Donkie/SpoolmanDB) | Downloaded compiled export: 10,058 rows, 87 brands; 6,636 distinct manufacturer/material/name/color combinations | Hex and optional transmission distance; no Lab fields in export | Useful alternative, but smaller coverage than OFD; not integrated |
| [TheFilamentDB](https://thefilamentdb.com/database) | Export documentation reviewed; bulk download could not be retrieved in this environment, so coverage was not independently counted | Documentation says hex can be inferred from color name | Not integrated; insufficient advantage over OFD for this converter |

Counts are snapshots, not guarantees. SpoolmanDB's compiled rows include size,
diameter and spool variants; comparing its raw row count with OFD color variants
would overstate its coverage. OFD imports one row per stable variant UUID without
expanding spool sizes. Explicit multicolor swatches, coextruded and gradual-color
traits, and names identifying rainbow/gradient/multicolor products are excluded
because the palette represents each slot with one color. This does not guarantee
every remaining product is opaque or suitable for mixing.

The local OFD import returns ten SUNLU results for `cyan`, including PLA+ 2.0
Cyan (`#00A3E0`). SpoolmanDB also lists SUNLU PLA+ Cyan (`#00A3E0`). The existing
FilamentColors snapshot has cyan entries but no matching SUNLU cyan. Product
lines stay distinct; a shared brand and color name is not enough to merge them.

## Storage and operation

The UI remembers the selected source in browser storage. Search, pagination,
download status and refresh all use that source. Public users can switch between
operator-populated caches but cannot refresh them or read private manual values.
Switching sources does not change a filament already chosen for the palette.

Search splits the query at whitespace and requires every term to match. Literal
substrings match the brand, name, material, or hex code. When the term and the
color-name word both have at least four letters, search also accepts one insertion,
deletion, substitution, or adjacent transposition, such as `cayn` for `Cyan` or
`magneta` for `Magenta`. Literal matches come first. Brand and material filters
use case-insensitive exact values.

`CHROMA_DB` or `--db` sets the base path. FilamentColors retains that original file;
OFD uses a sibling with `.ofd` before the suffix. Manual entries and overrides
belong to their selected source. Back up both files. Existing CLI/API operations
without a source retain FilamentColors for compatibility; specify `--source ofd`
on the CLI or `?source=ofd` on catalogue HTTP endpoints for OFD.

Each source has its own daily freshness, refresh lease and failure cooldown.
Downloads are bounded and published atomically. An invalid or incomplete refresh
leaves the previous snapshot usable. OFD uses its compressed bulk export, avoiding
thousands of requests on a Raspberry Pi. Searches are entirely local after sync.

## Attribution

OFD data is MIT licensed, copyright SimplyPrint ApS and the Open Filament Database
contributors. See the [full notice](open-filament-database-LICENSE.txt) and
[upstream repository](https://github.com/SimplyPrint/open-filament-database).
Contributions can be made through [Open Filament Database](https://openfilamentdatabase.org/).
FilamentColors is credited in the UI and [source notes](filamentcolors-api.md).
SpoolmanDB is MIT licensed. TheFilamentDB documents CC-BY 4.0 attribution to
issou.best; neither of those two datasets is bundled or imported by the app.
