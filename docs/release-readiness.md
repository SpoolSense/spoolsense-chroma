# Release readiness

The first release should be described as an experimental color-planning and
3MF-conversion beta. It does not establish printed-color accuracy or universal
printer compatibility. Remaining work is prioritized below; feature ideas do
not all block a beta.

Primary deployment is a native service beside Klipper on a Raspberry Pi, or
Docker on a local computer or server. [Start here](start-here.md) covers both.
The repository is public; the application is on `dev`, with no release on `main` yet.

## Implemented for the beta

- Original/estimated 3MF previews, uploads, one-to-16 physical slots, two
  selectable filament databases and private manual catalogue records.
- Portable published OrcaSlicer 2.5.3 export; separate Bambu Studio 2.9.2.62
  P3C export with supplied stock profiles. Download names use `-ss_chroma`.
- Experimental Yule–Nielsen sidewall prediction, preserving measured inputs
  for plain recipes. Published-data comparisons and a reproducible benchmark
  are in [color prediction](color-prediction.md).
- Default universal 16-color reference in a 4 × 4 grid on a shared white base,
  with 6 mm towers and black numbers.
  Gray remains number 12; target colors do not depend on the loaded filaments.
- Exact-recipe test tiles with raised numbers and text/JSON keys. The UI lets
  users choose up to 36 targets. Changing hex clears stale measured Lab.
- Text poor-match labels, numerical differences, slot numbers and measurement
  provenance so red/green distinctions are not the only way to use the app.
- Export ratios compatible with the supported slicer editors: no more than
  three components and no share below 10%. The Python solver also enforces
  that minimum, including its 5% search grid; older 5/95 results are excluded.
- Upload/geometry limits, bounded job concurrency and tests that reject
  overload before consuming the body and recover after a failed compute job.
- GPL-3.0-only license, preserved third-party notices, locked packaging and
  ARM64 container setup with configurable memory/CPU limits.
- Recipe CLI with table/JSON output using the same planner as the web workbench.
- Optional Spoolman connection, inventory search and selection, typed
  optical-field reads and local measurement association with verified spool IDs.
- Reviewed direct Spoolman spool-field saves, Klipper and Home Assistant inventory,
  desk RFID identity and verified-slot inline capture.
- Optional host-side device correction profiles with independent validation,
  explicit selection and retention of original device readings.

## Required before claiming validated print results

1. Open an exported numbered test in Orca's published-project workflow, check
   relocated part/paint assignments, slice with the actual printer and record
   the result. Prior GUI import verified presets and recipe relocation; it did
   not verify the complete sliced portable project. No normal desktop slicer
   configuration should be modified by automated checks.
2. Print numbered upright samples on the actual machine/spools. Include pure
   slot controls, C+Y and M+Y blends, and any extra-slot colors. Record nozzle,
   fixed layer height, brand/material/batch, slot mapping and lighting. Compare
   measured Lab on sidewalls where possible. Reserve at least one distinct
   ratio for validation rather than fitting. Issue #20 remains open.
3. Exercise a representative model on physical Raspberry Pi hardware and
   observe latency and peak memory. ARM64 Linux VM checks are not Pi timings.

## Current hardware evidence

Basic TD1S USB discovery and repeated captures have been exercised on macOS.
Two Sky Blue captures returned TD 3.3 mm and nearby hex colors; an unstable
fluorescent sample was rejected. No known-reference correction accuracy has been
established. Initial Bambu reference prints have been reviewed visually; controlled
sidewall measurements, portable Orca slicing and physical Pi checks remain open.

## Recorded software checks

The dated entries below describe what ran at that time. Their test counts and
hardware limitations are historical, not the current feature inventory.

Checks for host-side device correction on December 8, 2026:

- Locked scanner dependency sync and Ruff passed; 624 Python tests passed.
- Simulated browser checks covered reference capture, profile preview/save,
  explicit selection, corrected approval, raw-reading retention and reload.
- Fresh documentation screenshots used an isolated database and simulated scanner.
  They contain no personal device identifiers or inventory settings.


Checks after printed calibration, advisor and shared-filament planning on
December 6, 2026:

- `.venv/bin/python -m pytest -q`: 519 passed with the same three dependency
  warnings. `.venv/bin/ruff check .`, JavaScript syntax and `git diff --check`
  passed. No existing test assertions were weakened for these features.
- Eight Chrome suites passed: advisor, filament usage, printed calibration,
  recipe overrides, workbench, inventory, scanner reference and scanner capture.
  Advisor/catalogue and inventory browser responses were mocked; recipe,
  calibration, swatch/3MF export and simulated capture workflows used local APIs.
- `UV_CACHE_DIR=/private/tmp/chroma-uv-cache uv build --offline` built wheel and
  source archive. The wheel includes the Rahb coefficients and both model license
  notices. Optional Rahb predictions matched a pinned C++ oracle on 1,200 seeded
  recipes; published-data comparisons are recorded in color-prediction.md.
- Calibration measurements in automated tests are synthetic. No physical TD1S,
  printer or Pi validation was performed. #27 still needs actual sliced
  tool-change/purge estimates; occupied physical slots are reported separately.


Checks after recipe overrides and scanner reference checks on December 6, 2026:

- The full Python suite passed 414 tests with the same dependency warnings.
  New coverage includes manual recipes in actual 3MF/swatch exports, CLI manual
  catalogue records and overrides, reference-report ownership and validation,
  and original conversion goldens for both slicer formats.
- Chrome browser checks passed for recipe overrides, reference-check JSON
  downloads, scanner simulation, the workbench and inventory settings. Delayed
  responses cannot apply a recipe or reference report to a changed selection.
- Original painted-cube fixtures replace the need to redistribute a third-party
  model for golden regression tests. See [conversion fixtures](conversion-fixtures.md).
- TD1S device calibration and physical accuracy remain unverified. See the
  [vendor workflow and reference checks](td1s-calibration.md), tracked in #38.

Checks after webpage connection settings on December 6, 2026:

- `.venv/bin/pytest -q`: 347 passed with the same three dependency warnings;
  `.venv/bin/ruff check .`, JavaScript syntax checks and `git diff --check` passed.
- The inventory browser suite passed with mocked settings, including draft
  connection tests, saving, token removal, disconnect and late responses.
- A separate Chrome test used a real local Spoolman service: tested and saved
  the connection through the webpage, listed inventory and selected a spool.
  Settings survived both page reload and a Chroma restart. The test changed
  only local Chroma connection settings; Spoolman requests were read-only.

Checks after the inventory/recipe CLI update on December 6, 2026:

- `.venv/bin/ruff check .` and `.venv/bin/pytest -q`: passed, 329 tests with the
  same three dependency warnings below.
- `tests/browser/inventory.cjs`, `tests/browser/scanner.cjs` and
  `tests/browser/workbench.cjs`: passed in headless Chrome. Inventory requests
  were mocked; scanner regression checks used the actual simulator API.
- Inventory checks cover connection/auth errors, typed optical fields, search,
  missing colors, stale selections, public-mode isolation, local measurement
  precedence, explicit approval and simulated/real scope separation.
- The client also passed an isolated smoke check against Spoolman v0.23.1's
  actual API routes with a fresh in-memory database. No live inventory was
  contacted or changed. Remote measurement synchronization remains unfinished.
- Recipe CLI tests compare table/JSON results with the web API and verify input
  bounds, physical slot order and slicer-compatible ratios.

Checks after the scanner update on December 6, 2026:

- `.venv/bin/ruff check .` and `.venv/bin/pytest -q`: passed, 267 tests with the
  same three dependency warnings below, including serial replay and a macOS
  pseudo-terminal through pyserial.
- `tests/browser/scanner.cjs` and `tests/browser/workbench.cjs`: passed in
  headless Chrome against the actual simulator API, including delayed responses,
  cancellation, explicit approval, footer credits and the Bambu mapping warning.
- The simulator API workflow captures, reviews, saves and converts a 3MF; tests
  cover ownership, busy responses, unstable readings, public-mode isolation and
  separation of simulated spool identities from real measurements.
- A base-only Python 3.13 installation captured simulated readings without the
  optional USB packages; real discovery provided the missing-extra instruction.
- Physical USB discovery on this Mac returned zero matching devices. No physical
  TD1S, Raspberry Pi, firmware idle behavior or DIY TD-1 compatibility was tested.

Earlier checks after the measurement/search update on December 6, 2026:

- `.venv/bin/ruff check .` and `.venv/bin/pytest -q`: passed, 234 tests with the
  same three dependency warnings below.
- `tests/browser/workbench.cjs`: passed against the measurement-aware API;
  `node --check src/spoolsense_chroma/static/app.js` and `git diff --check` passed.
- New tests cover SQLite upgrade and concurrent import, atomic replay/conflict
  handling, scope precedence, derived/measured Lab, CLI exchange, public catalogue
  isolation and typo search ordering/pagination.
- The preceding reference/export commit `1390f6a` passed GitHub CI on `dev`.

Earlier checks after the reference/capacity changes on December 6, 2026:

- `.venv/bin/ruff check .`: passed.
- `.venv/bin/pytest -q`: 194 passed with the same three dependency warnings below.
- `tests/browser/workbench.cjs` in headless Chrome: passed, including all 16
  reference targets, source download/reupload, nine-slot Orca conversion and
  mobile layout. Existing capacity/height test expectations were updated for
  the new limits and geometry; a failed-compute stub now returns a real scene.

Earlier checks on December 6, before these reference/capacity changes:

- `.venv/bin/ruff check .`: passed.
- `.venv/bin/pytest -q`: 181 passed; three dependency warnings (optional SciPy,
  optional Matplotlib, and the Starlette/httpx compatibility deprecation).
- `node --check` on the app and browser harness: passed.
- `tests/browser/workbench.cjs` in headless Chrome: passed, including hex/Lab
  provenance, deuteranopia emulation, selection limits, swatch ZIP and Orca file
  downloads, recipe model identifier and mobile width.
- `uv lock --check --offline`, `git diff --check` and
  `docker compose config --quiet`: passed.
- `uv build`: wheel and source archive built; checked the GPL metadata and
  license notices, plus documentation, browser tests and original example in
  the source archive. The initial offline-environment build could not resolve
  setuptools; it succeeded once package-index access was permitted.
- `docker build --platform linux/arm64` and the isolated container smoke script:
  passed. The first image build exposed the missing `.dockerignore` license
  exception; that was fixed before the successful build.

The earlier reference/export commit passed remote CI. No new slicer GUI
validation, physical print or physical-Pi benchmark was performed for those changes.

## Public deployment and publication

Set an HTTPS reverse proxy, allowed hosts, rate/connection limits, request
timeouts and monitoring as described in [deployment](deployment.md). Populate
both catalogues and verify persistence after restart. The container memory limit
is containment, not a promise that every allowed geometry fits within it.

Review and commit the candidate on a work branch; run CI, then explicitly
authorize pushing/merging, creating a tag and changing repository visibility.
The GitHub repository is already public. Updating `dev` does not publish a
package, container image, release tag or hosted website.
Ship the matching source and license notices with distributions.

## Follow-up features

Printed recipe lookup profiles and independent holdout reports are implemented
in #28, alongside a bounded catalogue advisor (#26). Neither establishes
accuracy for unmeasured recipes or arbitrary printers. Per-color overrides
(#21) are implemented. The fewer-filaments preference addresses occupied slot
count; actual swap/purge estimates (#27) still require slicing. Physical
calibration and TD-aware prediction need measured prints. Third-party Grinch
redistribution rights remain unknown; original fixtures cover format regression.

## New integration issues: implementation order

| Priority | Issue | Current position |
| --- | --- | --- |
| 1 | #32 measurement storage | Local schema, migration, selection, import/export and solver adapters implemented. Direct Spoolman spool-field schema and retry provenance implemented; see [save contract status](measurements.md#spoolman-save-contract-status). |
| 2 | #30 TD1S driver | Optional pinned serial adapter, bounded service, replay tests, simulator and CLI implemented. Physical acceptance remains open; see [scanner checklist](scanner.md#hardware-acceptance-checklist). |
| 3 | #31 scanner API/settings | Local discovery/settings, owned capture/cancel/status and approval UI implemented and tested with simulation. |
| 4 | #34 Spoolman integration | Inventory, local ledger association and direct spool-extra writes implemented with field consent, full-map merge, conflict checks and idempotent retry; no middleware write path. See [inventory](inventory.md). |
| 5 | #33 measurement/RFID workflow | Inline mappings require a verified loaded spool and revalidate before approval. Desk selection supports manual Spoolman or direct MQTT/HTTP from an unlisted reader. Physical acceptance remains open. |
| 6 | #35 printer palette sync | Accepted providers: Klipper via one middleware connection per printer; Bambu via Home Assistant tray entities. Both adapters implemented; Klipper needs middleware's versioned #130 endpoint, and physical provider acceptance remains open; see [integration plan](integration-plan.md). |
| 7 | #37 deployment workflow | Accepted native printer-Pi uv/systemd profile with one-CPU budget, low priority and one compute/upload/thread; separate Docker host with scanner extra and USB/group mappings. Profile/unit/container changes implemented; actual systemd, Docker runtime and physical Pi/USB validation remain open. |
| 8 | #36 TD-aware prediction | Requires printed measurements and held-out comparisons, not just software implementation. |

The code now covers #19 test swatch export and #22 mapping/material warnings.
#21 per-row recipe overrides are implemented and tested. #25's original two-extra-slot limit
was superseded by 16-slot palette support. Printer inventory now preserves
physical positions; unsupported or unresolved layouts require manual configuration. #29 is closed: licensing, publication and baseline documentation are complete.
Release packaging and final validation remain separate work.

Following the user's request to close completed, tested issues, #5, #6, #7, #8,
#9, #11, #13, #19, #22 and #31 were closed against the existing implementation and passing CI.
Hardware-dependent issues remain open until their physical checks are recorded.

HueForge filament-library import is planned in [#53](https://github.com/SpoolSense/spoolsense-chroma/issues/53).
Review follow-ups #40–47 and integration follow-ups #51 remain open. These include
conversion edge cases, calibration/provenance handling, catalogue scheduling,
browser CI and Spoolman concurrent-write behavior. Do not describe the beta as
free of known issues.

Issue cleanup on December 8, 2026: #1 and #3 were closed as superseded by the
original conversion fixtures; #2 was closed because the Bambu format research is
documented; #29 was closed because licensing, documentation and repository
publication are complete. #20, #24 and #30 now name their remaining validation
work explicitly. No 1.0.0 release is implied by these closures.

The device-correction review fixes passed 626 Python tests, Ruff and the updated
simulated browser workflow. Coverage includes oversized Unicode profiles, total
provenance size and discarding a failed correction to capture without a profile.
