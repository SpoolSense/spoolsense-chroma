# Bambu Studio mixed-filament projects

The exporter targets Bambu Studio 2.9.2.62, P3C with a 0.4 mm nozzle, the 0.20 mm Standard process and Generic PLA. It builds a new, unsliced project. Each host needs Studio’s stock BBL profiles for the target release. On macOS the default location is the installed application's `Contents/Resources/profiles/BBL`. On Windows the standard `Bambu Studio/resources/profiles/BBL` folder under Program Files is detected. Other installations can set `CHROMA_BAMBU_PROFILES` to the corresponding folder. Keep its `machine`, `process` and `filament` directories with their inherited and included presets. The application reads these files locally during export. [Studio v02.09.02.62 profiles](https://github.com/bambulab/BambuStudio/tree/v02.09.02.62/resources/profiles/BBL)

## Project settings and assignments

`Metadata/project_settings.config` contains JSON with the physical slots first, followed by one slot per distinct two- or three-filament recipe. A single-filament match uses its physical slot directly. These fields were compared against a working converted Grinch project and Studio’s published configuration definitions. [PrintConfig.cpp](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/src/libslic3r/PrintConfig.cpp)

| Setting | Representation |
| --- | --- |
| `filament_colour` | Hex display color per slot |
| `filament_is_mixed` | Array of strings, `"0"` for physical and `"1"` for mixed |
| `filament_mixed_components` | Comma-separated **one-based physical slots**, such as `"1,3,5"` |
| `filament_mixed_sublayer_ratios` | Corresponding fractions summing to one, such as `"0.45,0.35,0.20"` |
| `enable_mixed_color_sublayer` | `"1"` enables sublayers |
| `filament_self_index` | One-based slot number repeated for its extrusion variants |

Native Bambu input retains mesh topology, component transforms and object/part filament assignments. Paint stores a reversed hexadecimal tree per face. The exporter keeps the split nodes and replaces their slot-valued leaves. It rebuilds project and plate metadata, excludes source G-code, and uses fixed layer height. It exports one selected source plate. Multi-plate projects open a plate picker in the workbench. Negative parts retain their meshes, component transforms and subtype so Studio can apply the cutouts. The preview omits these cutouts and its area totals are approximate. For portable core 3MF, the exporter groups full-resolution placed meshes as parts of one assembly and translates them together to bed center and Z=0. A preview warning about missing or approximate color blocks export. The negative-volume warning permits native export because those parts are retained. [Studio 3MF reader and writer](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/src/libslic3r/Format/bbs_3mf.cpp)

## Local slicer verification

With five physical filaments the following command was run on the converted original demo rocket and a privately held multicolor Grinch. Substitute the project and output directory to repeat the check with Bambu Studio installed.

```sh
/Applications/BambuStudio.app/Contents/MacOS/BambuStudio --slice 1 --outputdir /tmp/chroma-slice converted.3mf
```

| Project | Mesh triangles in Studio | Virtual slots | Physical slots consuming material | CLI result |
| --- | ---: | ---: | --- | --- |
| Demo rocket | 1,356 | 5 | 1, 2, 3, 4, 5 | 0, floating cantilever warning |
| Grinch | 669,560 | 2 | 1, 2, 3, 4, 5 | 0 |

The CLI emitted G-code and wrote `result.json` with `return_code: 0` in both cases. Its G-code processor also logged a diagnostic about `T65535`, the filament-unload command in the stock P3C end sequence. The Grinch source and output had the same surface area and painted-leaf count for each of their four target regions. Third-party geometry is excluded from the repository. The automated tests use synthetic packages.

Review placement, purge tower clearance, support needs and physical slot assignments in Studio. Initial reference prints have been reviewed visually, but controlled sidewall color measurements and a complete mapping acceptance record remain outstanding. Output currently uses Generic PLA for PLA/PLA+ inputs. Other materials are outside the supported export format. OrcaSlicer has a separate [export target](orca-export.md).
