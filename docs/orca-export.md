# Portable OrcaSlicer export

Choose **OrcaSlicer** beside **Download converted 3MF**. Chroma exports a published
3MF containing the model, painted color assignments, physical filament colors
and mixed-filament recipes. It contains no printer preset. This is the browser's
default export target; a previously selected available target is remembered.

## Open and slice

1. In OrcaSlicer 2.5.3, select your actual printer and nozzle and your usual process
   and filament presets.
2. Open the downloaded `original-name-ss_chroma.3mf` as a published project and
   apply the published color settings.
3. Review the physical filament mapping, mixed slots and mixed-color sublayers.
   Your printer needs a supported way to switch the required physical filaments.
4. Arrange the model on your bed and check supports, purge-tower clearance and
   the sliced preview before printing.

The export does not set nozzle diameter, bed dimensions, layer height,
temperatures, speeds or machine G-code. Orca retains the receiving printer and
process settings while applying the published color information. Importing only
geometry or opening in an older slicer can lose the mixing recipes; use the
published-file workflow in the documented Orca version.

## Nozzle and layer height

The nozzle selected in Orca must match the installed nozzle. Chroma does not
require everyone to use a 0.4 mm nozzle. Layer height affects the optical result
of alternating filament layers; enabling mixed-color sublayers splits mixed
layers more finely. There is no physically validated universal layer height for
Chroma's recipes. Use settings supported by your printer/nozzle and verify a
small sample before relying on the predicted color. Changing nozzle, layer
height or filament can change the printed appearance.
Orca also warns that variable layer height with mixed-color sublayers can impair
blending. Use a fixed layer height for initial comparison samples.

## Server operation

No Orca profile bundle or slicer installation is required on the server or Pi.
The previous fixed P1S export and `CHROMA_ORCA_PROFILES` requirement have been
replaced by published metadata. Bambu export remains a separate printer-specific
target with its own stock-profile requirement.

Models are unsliced: the site never generates G-code or sends files to a printer.
The same upload and geometry limits apply as for Bambu export. For multi-plate projects, choose one plate in the workbench; its selected instances and negative parts are retained in the exported project.
Private source assets and printer presets are not copied into the published
file. Physical printing and color accuracy remain unverified.

## Compatibility and validation

The serialization follows OrcaSlicer's v2.5.3 published-file export and import
code, including mixed-filament definitions. The published-file receiver is a
GUI workflow; simply slicing its geometry with the CLI does not validate that
workflow. The earlier successful P1S CLI slices validated the previous fixed
profile exporter and must not be treated as validation of portable import.

The installed Orca 2.5.3 GUI opened a generated published demo in a separate
temporary data directory. An A1 mini with a 0.2 mm nozzle and 0.10 mm process
remained selected. Four existing physical PLA slots were retained, including an
extra unused slot. All five exported mixed recipes were relocated to slots 5–9
with their exact component IDs and ratios, confirmed from Orca's saved test
configuration and runtime logs. The test instances were closed afterward;
the user's normal Orca session and configuration were not modified.

The source applies that relocation map to parts and painted faces. Runtime
part-assignment capture and slicing of the published import have not been
verified. These import checks do not establish print quality at 0.10 mm.

Automated checks cover metadata without printer presets, color/geometry
round trips, published-file re-conversion, subdivided paint and Bambu export
compatibility. Earlier ad hoc headless browser checks covered re-upload and both
slicer selections. The checked-in `tests/browser/workbench.cjs` covers the hex/Lab
editor, recipe metadata, swatch selection and downloads, Orca conversion naming,
and a narrow viewport without overflow.

See [mix ratio limits](mix-ratios.md) for the supported 10% minimum share and
three-component limit. These are distinct from a chosen physical layer height.

Sources: [Publish 3MF release notes](https://www.orcaslicer.com/wiki/releases/release_2_5_0_alpha/#publish-3mf),
[OrcaSlicer v2.5.3 source](https://github.com/OrcaSlicer/OrcaSlicer/tree/v2.5.3),
[3MF core specification](https://3mf.io/spec/core-v1-3-0/).
