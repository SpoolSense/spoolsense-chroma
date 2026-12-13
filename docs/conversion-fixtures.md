# 3MF conversion regression fixtures

The [painted cube pair](../tests/fixtures/conversion/painted-cubes.3mf) is an
original single-plate project with two 2 mm cubes in a separately referenced
model. One component is rotated and translated. Unpainted faces use the object
or part assignment. One painted face uses a split tree and the two cubes also
have whole-face paint. [Fixture provenance](../tests/fixtures/conversion/README.md)

The test supplies fixed recipes to isolate the 3MF format from changes in color
prediction. The two target colors using the same three-filament mix share one
virtual slot, even when the input lists the components in a different order.

| Source color | Export slot | Physical components | Surface area |
| --- | ---: | --- | ---: |
| `#E33D41` | 3 | Slot 3 | 21 mm² |
| `#5E75B8` | 4 | Slots 1, 2, 3 at 31%, 28%, 41% | 3 mm² |
| `#F4C34A` | 5 | Slots 1, 2 at 35%, 65% | 22 mm² |
| `#6C4DCA` | 4 | Slots 1, 2, 3 at 31%, 28%, 41% | 2 mm² |

Run the fixtures with no slicer installation required.

```sh
uv run pytest -q tests/test_conversion_goldens.py
```

- `bambu-settings.json` checks the full Bambu project configuration written with
  the synthetic P3C profiles, including physical and virtual slots, profile
  inheritance and per-slot extrusion variants.
- `orca-published.json` checks the published settings and material selections
  embedded in the root model. The exported archive has no project preset.
- `model.json` checks that each export preserves the component references,
  placement and part structure and remaps the object and part slots and paint
  leaves. The split tree stays intact. The exported member list excludes the
  source toolpath.

The reader reopens each converted archive and checks the placed vertices,
decoded triangles, per-triangle colors and total area for each resulting color.
The tests compare parsed XML and JSON values, leaving ZIP timestamps and
serialization whitespace out of the comparison. Orca's delimiters and paint
encodings are compared as written. Review any fixture change against the export
format before updating the expected values. These automated checks cover
archive structure and reader behavior. Opening, slicing and printing remain
separate checks. [Bambu Studio format](bambu-3mf-format.md) · [OrcaSlicer export](orca-export.md)
