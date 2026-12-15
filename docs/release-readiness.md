# Release readiness

Version 1.0.0 is being prepared for the first public release. The repository is
already public. The release still needs final checks, promotion to `main`, a
version tag and a GitHub release. Updating `dev` alone does not publish a release.

Chroma runs locally in a browser. Native installers are the recommended route
for Mac and Windows USB scanners; Linux can run natively or in Docker. Raspberry
Pi uses the native service. See [Start here](start-here.md).

## Completed validation

- Real TD1S captures and real Nix Mini 3 USB captures on macOS.
- Windows 11 x64 in Proxmox: installation as a normal logged-in user, desktop
  launch with one server, browser preview, recipe solving, portable 3MF
  conversion, and color-sample export. The installer used private Python 3.12;
  Python and Git were already present on the VM, so absence of both was not
  separately tested.
- Windows update while running and while stopped. A synthetic saved measurement
  and connection settings survived unchanged. The test record was removed after
  verification. The checks used isolated data, not the Mac's measurement store.
- Real USB passthrough into Windows: TD1S discovery and three stable readings;
  Nix Mini 3 discovery and a real capture of its supplied test card. These checks
  establish communication and capture, not independent color accuracy.
- Bambu reference, sidewall, white-replacement and mixed-color test prints.
  Multiple photos and later Nix coupon measurements were used to assess printed
  results. These are useful evidence for the tested spools and process, not a
  guarantee for every filament or printer. See [color prediction](color-prediction.md).

## Awaiting testing

- **Physical Raspberry Pi performance:** conversion time and peak memory on a
  real Pi, including coexistence with Klipper. ARM64 VM/container checks do not
  establish physical Pi performance. Start with the printer idle.
- **Complete portable Orca slicing validation:** open the exported published
  project, check part/paint assignments, select the actual printer and process,
  then slice and inspect the result. File-level tests and import checks already
  exist; the complete slicer workflow is awaiting testing.

These two items remain documented limitations for the first release. They do
not require another color-test print campaign before launch.

## Scope and follow-ups

- Color recipes estimate layered sidewalls. Automatic TD1S prediction uses
  paired raw-filament color/TD readings; Nix printed-surface measurements use
  the color model. Neither path silently applies a personal filament profile.
- Pi and Linux Docker USB capture, Windows reboot persistence, and a full
  unplug/reconnect acceptance matrix remain unverified. Mac/Windows USB results
  do not establish Docker Desktop USB forwarding.
- Scanner correction accuracy needs independently known references. A stable
  reading alone is not an accuracy claim.
- Automatic Linux update backups are implemented. Mac and Windows retain the
  data folder and previous program version; keep a private data backup before
  updating. Program rollback is not database rollback.
- Additional import formats, printer targets and the separate scanner hardware
  prototype are follow-up work. They do not block this release.

## Release checklist

- [ ] Final release checks pass for the candidate commit.
- [x] Stable installers and updates use `main`; `dev` stays opt-in.
- [x] README, setup guides and changelog match the candidate.
- [ ] Reviewed release changes are promoted to `main`.
- [ ] Create the `v1.0.0` tag and publish the GitHub release with installation links.

## Recorded software checks

The dated entries below describe what ran at that time. Their test counts and
hardware limitations are historical, not the current feature inventory.

Release-candidate checks on December 14, 2026:

- `uv sync --locked --extra scanner --python 3.12` and
  `uv run --no-sync ruff check .` passed.
- `uv run --no-sync pytest -q`: 1,023 passed and 107 skipped on macOS.
  The first sandboxed run blocked temporary socket listeners; the rerun with
  localhost access passed without changing those tests.
- Isolated Linux tests: 98 installer/boundary checks passed; one ShellCheck test
  skipped because that tool was absent. All 35 updater checks passed, including
  stable-channel updates, private data backups and wrong-channel rejection.
- An isolated Mac candidate installation used the default `main` channel.
  Reinstalling while running preserved a synthetic saved measurement and
  hardware settings. Reinstalling while stopped kept it stopped. The temporary
  application was uninstalled after checking; the existing Mac data was untouched.
- `uv build` produced the wheel and source archive. Package checks verified
  frontend assets, scanner resources, licence notices and installer scripts.
  Updated local documentation links and shell syntax were also checked.
- Current workbench, Settings, simulated TD1S capture and correction-setup
  screenshots were captured on a separate demo instance with no page errors.

These checks use the candidate source. A new CI run and review are still needed
before promotion. The public `main` download changes only after promotion.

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
