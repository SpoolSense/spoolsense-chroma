# Changelog

User-facing changes are recorded here. Version 0.99.0 was the development
prerelease. The first public release is 1.0.0.

## 1.0.1

### Added

- Edit details for local filaments to save material and optional brand once.
  Saved TD1S and Nix readings fill in those details when selected, including
  after a new scan with the same spool label. Measurement values stay unchanged.

### Fixed

- Bambu Studio profiles are detected in standard Windows installation folders,
  with setup help when export profiles are unavailable.
- The filament picker offers a catalogue download when no catalogue is loaded.
- Any physical palette slot can be removed, down to a single filament.

## 1.0.0

### Added

- Native Mac and Windows installers with desktop launchers, private Python
  runtimes, USB scanner support and updates that preserve saved measurements.
- Stable `main` install/update defaults, with development builds available
  explicitly. Linux updates support both channels and back up managed data.
- Nix Mini 3 printed-surface measurements, a quick Take measurement action,
  saved local filaments, and printable measurement coupons.
- Color-sample downloads for all selected recipes or a single recipe.
- Recipe previews while editing, 10% arrow steps, total validation and
  single-filament recipes. A color wheel supports manual filament selection.
- A Settings area for hardware, integrations and catalogues; clearer filament
  names and drag, touch and keyboard ordering in the physical palette.
- Larger-model support and a plate picker for multi-plate projects.
- Browser checks in CI, improved integration handling and automatic Linux
  update backups with preservation checks.

### Changed

- Automatic prediction uses paired TD1S color/TD readings when available.
  Nix printed-surface colors use the color model. Personal printed-response
  profiles and experimental overrides remain optional under Advanced.
- Sample recommendations accompany poor predicted color matches.
- Raw measurements remain separate from catalogue colors and printed profiles.

### Validation and limitations

- TD1S and Nix Mini 3 USB captures passed on macOS and Windows 11. Windows was
  tested in Proxmox with USB passthrough, including native installation and
  updates with measurements/settings retained.
- Bambu sidewall studies, mixed-color prints and Nix coupon measurements provide
  evidence for the tested materials and settings. Predictions remain estimates.
- Physical Raspberry Pi performance and complete portable Orca slicing
  validation are **awaiting testing**. Pi/Linux Docker scanner acceptance and
  additional Windows recovery checks remain follow-ups.
- See [release readiness](docs/release-readiness.md) for the tested scope.

The entry below records the earlier development stage; its validation notes
are historical and are superseded by the current status above.

## 0.99.0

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
