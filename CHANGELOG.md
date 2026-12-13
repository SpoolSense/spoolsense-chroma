# Changelog

User-facing changes are recorded here. Version 0.99.0 is the development
prerelease on `dev`; 1.0.0 is reserved for the public launch.

## 0.99.0 (Unreleased)

### Added

- Local browser workbench with 3MF uploads and linked original/converted previews.
- Configurable palettes with 1–16 physical filaments, automatic recipes, manual
  recipe overrides and a preference for fewer occupied slots.
- Bambu Studio P3C export and portable OrcaSlicer published-3MF export.
  Converted downloads use the `-ss_chroma.3mf` suffix.
- Built-in 16-color reference, numbered recipe swatches and text/JSON color keys.
- Locally cached Open Filament Database and filamentcolors.xyz catalogues,
  manual filament entries and an extra-color advisor.
- Printed-recipe lookup profiles with independent validation samples.
- Optional TD1S capture, explicit measurement approval, reference checks and
  a local measurement ledger with JSON import/export.
- Optional software device-correction profiles with separate validation samples.
  Approved measurements retain original device readings and the applied profile.
- Spoolman inventory selection and reviewed saves to individual spool fields.
- SpoolSense middleware inventory for Klipper, Home Assistant tray inventory for
  Bambu, direct desk RFID identification and verified-slot inline measurements.
- A printer-Pi systemd service with CPU/concurrency limits, Docker Compose setup,
  optional USB scanner support and persistent data storage.
- A Start here guide for Pi and Docker, refreshed screenshots and setup references.

### Changed

- The default model is the numbered 4 × 4 color reference on a shared base.
- Orca exports carry color settings without choosing a printer or nozzle.
- Editing a filament's hex color clears stale measured Lab values.
- Host integrations and private measurements stay unavailable in public mode.

### Validation and limitations

- Color prediction remains experimental. TD is retained as metadata and does
  not yet alter mixing predictions.
- Basic TD1S captures have been exercised on macOS. Device correction accuracy,
  full USB acceptance and physical Pi performance still need testing.
- Initial Bambu reference prints have been reviewed visually. Controlled sidewall
  measurements and complete portable Orca slicing validation remain outstanding.
- Known follow-ups are listed in [release readiness](docs/release-readiness.md).
  HueForge library import is planned in
  [issue #53](https://github.com/SpoolSense/spoolsense-chroma/issues/53).
