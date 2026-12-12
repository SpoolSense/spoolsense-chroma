# 3MF preview and target extraction

The reader follows the package start relationship, resolves printable build items and their components, and transforms each placed mesh into millimeters. It reads external model parts addressed by the 3MF Production extension inside the same archive. Multiple placements count separately. For projects with multiple plates, the workbench asks which plate to load before reading its meshes. Preview, target colors and conversion use that selection. **Change plate** opens the picker again. The Python reader accepts an optional `plate` number; without it, it previews all build items. [3MF Core](https://github.com/3MFConsortium/spec_core/blob/master/3MF%20Core%20Specification.md) · [Production extension](https://github.com/3MFConsortium/spec_production/blob/master/3MF%20Production%20Extension.md)

Each target reports its display RGB, painted triangle count and area in mm². Area sums the placed triangle surfaces, including internal faces where shells overlap. A subdivided face contributes a triangle for each painted leaf. Colors come from core base materials, Materials extension color groups, or supported slicer assignments. Gradients use the first vertex color and transparency is displayed as opaque. Both approximations produce warnings. [Materials extension](https://github.com/3MFConsortium/spec_materials/blob/master/3MF%20Materials%20Extension.md)

## Studio and Orca projects

The reader resolves one-based extruder assignments from the object and its parts in `Metadata/model_settings.config` against the `filament_colour` array in `Metadata/project_settings.config`. Parts inherit the object's extruder when appropriate. It decodes the slicer's reversed hexadecimal paint tree, including extended leaf states, subdivision along one, two or three edges, and inheritance from unpainted leaves. [Studio project reader and writer](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Format/bbs_3mf.cpp) · [Studio face serialization](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Model.cpp) · [Triangle subdivision and child order](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/TriangleSelector.cpp) · [Orca project reader and writer](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp)

Unresolved assignments, unsupported material properties and malformed paint appear gray and are excluded from target totals. Negative volumes are omitted from the preview with a warning, but native exports retain their geometry, transforms and negative-part roles so the slicer applies the cutouts. Target areas do not subtract those cutouts. Other modifiers, legacy volume-range assignments and textured surfaces remain unsupported for conversion. Selected plates export as one plate, centered as a group while preserving relative placement and Z heights. The preview estimates mesh surface coverage. Slicing, infill, layers and purge determine actual filament consumption.

## Size and display limits

The HTTP upload limit is 64 MiB. The Python reader accepts up to 64 MiB of ZIP data, 256 MiB of declared expanded data and 128 MiB per model XML. It accepts stored and deflated parts. Parsing takes place in memory with external entities and network access disabled. The following bounds apply during parsing.

- Up to 4,096 archive entries and 4,096 component visits, including build items.
- Up to 32 component levels, 3.2 million XML elements and 30,000 non-geometry elements.
- Up to five million placed paint-leaf triangles and four million placed vertices.
- Up to 256 target colors and 65,536 distinct face-property patterns per mesh.

Large scenes use vertex clustering toward a display budget of 28,000 faces. Each small part retains a minimum display budget of 16 faces. Target totals always use the original placed geometry including paint subdivisions. The Python call `read_3mf(data, simplify=False)` retains the full preview geometry. A format-preserving conversion must retain the source archive's mesh and project semantics.

## Reference checks

The original local Grinch project and its mixed-filament counterpart each contained 669,560 input triangles, including subdivided face paint. Both resolved to the same four coverage areas and 678,988 painted leaf triangles. Their preview meshes each contained 25,213 triangles.

| Original RGB | Converted RGB | Painted triangles | Surface area (mm²) |
| --- | --- | ---: | ---: |
| `#00AE42` | `#63B353` | 533,679 | 10,732.74 |
| `#FF0000` | `#D17C55` | 66,875 | 1,417.06 |
| `#FFFFFF` | `#FFFFFF` | 77,911 | 1,367.59 |
| `#000000` | `#000000` | 523 | 7.48 |

These private archives were read locally. The automated tests generate their own packages. The default download is the original [16-color reference](color-reference.md), with numbered upright tiles and fixed targets. Orbital Scout remains a geometry regression fixture with five core base materials, nine meshes and 1,356 triangles.
