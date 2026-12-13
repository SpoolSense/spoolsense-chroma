# Manual filament colors

Save your own filament colors in a local catalogue so you can find them from
the terminal or the workbench. Use one JSON file per filament. This sample uses
measured CIELAB and an illustrative transmission distance.

```json
{
  "name": "Example violet",
  "manufacturer": "Example brand",
  "material": "PLA",
  "lab": [52, 5, -7],
  "td_mm": 2.3
}
```

Supply a six-digit RGB `hex`, measured D65/2° `lab`, or both. Lab uses L*, a*, b*
order. Chroma converts Lab-only colors to a display hex, clipping colors outside
sRGB while preserving the original Lab coordinates for predictions. If your Lab
was derived from a hex color, supply that `hex` and use `"lab_provenance": "derived"`.
Chroma checks that the coordinates match the hex and stores the hex without
measured Lab. `manufacturer` and `material` default to `Manual` and `PLA`. Leave
`td_mm` absent or set it to `null` when unknown. An explicit `0` is retained.

```sh
spoolsense-chroma filaments add filament.json --source ofd
spoolsense-chroma search violet --brand "Example brand" --source ofd
```

The add command prints the new entry's `manual:ID`. Each add creates a separate
entry, even if the manufacturer, name and material match an existing swatch.
The CLI defaults to `filamentcolors`. Use `--source ofd` to add to Open Filament
Database, the default catalogue in the workbench. Choose the same catalogue
when searching. `--db` takes the base Chroma database path and overrides
`CHROMA_DB`. OFD stores its entries in a sibling database.

## Override a synced swatch

Search the local catalogue and copy the swatch's `source:ID` from the result.
Use the same `--source` and `--db` for the override as for the search.

```sh
spoolsense-chroma filaments add filament.json --source ofd --override source:example-id
```

The full JSON record supplies the color and labels shown in local searches.
Chroma keeps the override separate from the synced swatch, and later syncs
preserve it. Repeating the command for the same `source:ID` updates that
override. Public mode exposes synced swatches only.

For timestamped observations linked to individual spools or batches, use the
[local measurement ledger](measurements.md).
