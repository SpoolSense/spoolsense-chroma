# SpoolSense Chroma

Chroma is a self-hosted color-planning and 3MF-conversion tool. Run it alongside
Klipper on a Raspberry Pi, or in Docker on a local computer or home server.
Use the browser to choose physical filaments, compare model colors and download
an unsliced project for the supported slicer. [Start here](start-here.md)

## Workflow

1. Open a multicolor 3MF or use the built-in 16-color reference.
2. Configure 1–16 physical slots using catalogue colors, manual values, approved
   local measurements or Spoolman inventory. Match the actual printer's slot order.
3. Compare linked original and predicted views. The solver considers plain
   filaments and two- or three-filament recipes, with manual recipe overrides.
4. Download a converted 3MF or selected numbered test swatches. Check the file in
   the slicer and print. Chroma does not generate G-code or control the printer.
5. Compare upright printed faces. Instrument measurements can provide exact-recipe
   lookup profiles with separate validation samples. [Printed calibration](print-calibration.md)

## Slicer targets

| Target | Export behavior |
| --- | --- |
| OrcaSlicer 2.5.3 | Portable published 3MF with color assignments and recipes; the recipient selects their own printer, nozzle and process. No server profile bundle needed. |
| Bambu Studio 2.9.2.62 | P3C project with 0.4 mm nozzle, 0.20 mm Standard and Generic PLA presets, using a locally supplied stock BBL profile bundle. |

Both targets use mixed-color sublayers and currently accept PLA/PLA+. A larger
palette does not imply a new printer profile. Limits and verification are in
[Orca export](orca-export.md), [Bambu format](bambu-3mf-format.md) and
[mix ratios](mix-ratios.md).

## Colors and measurements

Open Filament Database is the default catalogue for product coverage;
filamentcolors.xyz is selectable for measured swatches. Each source is cached
locally. Manual values and spool measurements stay separate from downloaded
catalogue records. [Catalogue comparison](catalogue-sources.md)

The default Yule–Nielsen model estimates color from alternating sidewall layers.
It is experimental and does not account for nozzle, layer height or transmission
distance. The palette advisor ranks candidates for the loaded model; there is
no universally best sixth or seventh color. Prefer-fewer-filaments planning
counts occupied slots, not actual tool changes or purge. [Prediction](color-prediction.md)

The optional TD1S reads raw filament color and TD. Users review readings before
saving to the local ledger. Lab derived from device hex remains labeled as
an estimate. Optional Chroma correction profiles require known references and
retain the original readings; they do not change device firmware calibration.
[TD1S setup](scanner.md) · [Software correction](td1s-calibration.md)

## Integrations

- Klipper slot inventory comes from one SpoolSense middleware connection per
  printer. Bambu tray inventory comes from Home Assistant's ha-bambulab entities.
- Inline TD1S measurements require the mapped slot's verified loaded spool.
  Desk measurements use manual Spoolman selection or a separate RFID reader.
- Desk RFID identity comes directly from the scanner over MQTT, or HTTP without
  a broker. The desk reader must not be assigned a printer action in middleware.
- Approved measurements can be sent directly to individual Spoolman spool fields
  after a second review. Chroma sends no printer load, assignment or tag command.

The [integration plan](integration-plan.md) records the contracts and limitations.

## Deployment and storage

Python 3.12+, FastAPI, SQLite and a bundled browser interface form the application.
The printer-Pi service uses a dedicated environment, low scheduling priority and
bounded compute. Docker uses a persistent data volume. Defaults bind to localhost;
LAN access is an explicit choice. Chroma has no login.

Uploads are processed on the Chroma host and discarded after the response. The
optional public mode disables host integrations and private catalogue access.
Neither deployment requires a slicer process on the server. [Deployment](deployment.md)

## Remaining validation

Basic TD1S discovery and repeated captures have been exercised on macOS, and
initial Bambu reference prints have been inspected visually. These checks do not
establish absolute color accuracy, broad printer support or Pi performance.
Physical Pi load tests, the full USB acceptance checklist, portable Orca slicing
and controlled sidewall measurements remain outstanding.
[Release readiness](release-readiness.md) tracks the evidence and open work.

The repository is public and licensed GPL-3.0-only. Application development is on
`dev`; `main` has not yet received a release. Keep third-party notices with any
redistribution. [Licensing](third-party-notices.md)
