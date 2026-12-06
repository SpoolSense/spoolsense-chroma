# Release readiness

The first release should be described as an experimental color-planning and
3MF-conversion beta. It does not establish printed-color accuracy or universal
printer compatibility. Remaining work is prioritized below; feature ideas do
not all block a beta.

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

## Candidate checks

Checks repeated after the reference/capacity changes on December 6, 2026:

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

These are local checks. No new remote CI run, slicer GUI validation, physical
print or physical-Pi benchmark was performed for this candidate. There is no
repository `AGENTS.md` or `CLAUDE.md`; the supplied standing instructions applied.

## Public deployment and publication

Set an HTTPS reverse proxy, allowed hosts, rate/connection limits, request
timeouts and monitoring as described in [deployment](deployment.md). Populate
both catalogues and verify persistence after restart. The container memory limit
is containment, not a promise that every allowed geometry fits within it.

Review and commit the candidate on a work branch; run CI, then explicitly
authorize pushing/merging, creating a tag and changing repository visibility.
This work does not publish a package, image or website, or make GitHub public.
Ship the matching source and license notices with distributions.

## Follow-up features

Measured calibration profiles (#28) should precede accuracy claims or a
palette-advisor recommendation (#26). Neither the generic layer model nor
the optional Prusa correction is calibrated to an arbitrary user's printer.
Per-color recipe overrides (#21), swap/purge estimates (#27), fuzzy catalogue
search (#9) and broader printer/profile support can follow the beta. A
historical issue requesting bundled private Grinch fixtures should be rewritten;
redistribution rights have not been established. Original synthetic fixtures
cover automated format tests instead.

No GitHub issues are closed automatically by this readiness assessment.
