# Conversion fixture provenance

`painted-cubes.3mf` is an original synthetic project made from two 2 mm cubes.
Its 24 source triangles, four palette entries, transforms, paint and slicer
metadata were authored for this repository. It uses no downloaded geometry or
slicer profiles. Each archive member has a fixed timestamp. The cached toolpath
member contains only a placeholder comment.

The JSON files record the expected exports for the fixed recipes in
[`test_conversion_goldens.py`](../../test_conversion_goldens.py). The Bambu
profile data used in that test is synthetic. See the
[conversion fixture guide](../../../docs/conversion-fixtures.md) for the expected
slot assignments and checks.

From the repository root, run `uv run pytest -q tests/test_conversion_goldens.py`.
The tests cover Bambu project settings and Orca published metadata, geometry,
paint remapping and removal of cached toolpaths. They need no installed slicer.
Review format changes before replacing expected JSON values; these fixtures do
not establish successful slicing or printed-color accuracy. For a printable
reference, use [the color test](../../../examples/color-test/README.md).
