# Browser checks

The CI browser job runs every `.cjs` check in this folder against a fresh local
server and temporary database. It uses simulated TD1S readings, blocks physical
Nix capture, and supplies synthetic printer presets. It does not use the running
application or its measurements.

Run the same checks locally:

```sh
uv sync --locked --extra scanner
npm ci --prefix tests/browser --ignore-scripts
tests/browser/node_modules/.bin/playwright install chromium
uv run --no-sync python tests/browser/run.py
```

Pass filenames without `.cjs` to run selected checks, for example
`uv run --no-sync python tests/browser/run.py workbench scanner`.
Set `CHROMA_BROWSER_EXECUTABLE` only to use a locally installed browser instead
of the pinned Playwright Chromium build.

Logs and final-page screenshots go to `browser-artifacts/`. CI uploads that
folder when a check fails and retains it for seven days. The runner shuts down
each server and removes its temporary data even when a test fails. Fixtures do
not require USB devices, an inventory server or downloaded catalogue data.
