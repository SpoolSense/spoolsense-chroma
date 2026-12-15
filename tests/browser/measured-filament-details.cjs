// Mock scanner transport only; persist readings and details in the runner's scratch database.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const url = process.env.CHROMA_BROWSER_URL;
const persist = measurement => execFileSync(process.env.CHROMA_TEST_PYTHON, ["-c", `
import json, os, sys
from spoolsense_chroma.measurements import Measurement, MeasurementBundle, MeasurementStore
from spoolsense_chroma.storage import ColorStore
with ColorStore(os.environ["CHROMA_DB"]) as store:
    MeasurementStore(store.connection).import_bundle(MeasurementBundle(
        schema_version=1, measurements=[Measurement.model_validate(json.load(sys.stdin))]))
`, ], { input: JSON.stringify(measurement) });

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let source = "nix", measurement, scans = 0, saves = 0, patches = 0;
    let failDetails = true, releaseDetails, startedDetails;
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source, enabled: true, device_id: "fixture" } }));
    await page.route("**/api/nix/devices", route => route.fulfill({ json: { devices: [{ id: "fixture" }], capture: { available: true } } }));
    await page.route("**/api/scanner", route => route.fulfill({ json: { available: true, simulated: false, devices: [{ id: "fixture", label: "Test TD1S" }] } }));
    await page.route(/\/api\/(nix|scanner)\/captures(?:\/.*)?$/, route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/discard")) return route.fulfill({ json: { discarded: true } });
      if (path.endsWith("/save")) {
        saves++;
        persist(measurement);
        return route.fulfill({ json: { measurement, palette_values: measurement, saved: true } });
      }
      scans++;
      const body = route.request().postDataJSON();
      assert.equal(source === "nix" ? body.spool_label : body.scope_id, source === "nix" ? "Test nix spool" : "local:Test td1s spool");
      return route.fulfill({ json: source === "nix"
        ? { capture_id: measurement.id, capture_token: "fixture-token", measurement }
        : { id: measurement.id, token: "fixture-token", state: "complete", simulated: false, result: measurement, scope_id: measurement.scope_id } });
    });
    await page.route("**/api/saved-measurements/*/details?overwrite=false", async route => {
      patches++;
      assert.deepEqual(route.request().postDataJSON(), scans <= 2
        ? { material: "ASA", manufacturer: "Test brand" }
        : { material: "PETG", manufacturer: "Stale brand" });
      if (failDetails) return route.fulfill({ status: 503, json: { detail: "Temporary storage failure" } });
      if (startedDetails) await new Promise(resolve => { releaseDetails = resolve; startedDetails(); });
      return route.continue();
    });
    for (const [i, type] of ["nix", "td1s", "nix", "td1s"].entries()) {
      source = type;
      measurement = { id: `00000000-0000-0000-0000-00000000000${i + 1}`,
        scope: "spool", scope_id: `local:Test ${type} spool`, hex: "#008855", lab: [48, -38, 21],
        lab_provenance: "measured", td_mm: type === "td1s" ? 4.2 : null,
        source: type === "td1s" ? "biqu-td1s" : "nix-mini3-usb-experimental", device: "Test scanner",
        sample_type: type === "td1s" ? "raw_filament" : "printed_sample", stability: "stable", sample_count: 3,
        measured_at: "2026-12-15T12:00:00+00:00", raw_data: { simulated: false } };
      failDetails = true;
      await page.goto(url);
      await page.locator("#recipes tr").first().waitFor();
      await page.locator("#local-filaments-open").click();
      await page.locator("#local-filaments-add").click();
      await page.locator("#filament-name").fill(`Test ${type} spool`);
      await page.locator("#filament-brand").fill(i < 2 ? " Test brand " : "Stale brand");
      await page.locator("#filament-material").fill(i < 2 ? " ASA " : "PETG");
      await page.locator("#measure-filament").click();
      if (type === "td1s") await page.locator("#scanner-spool").fill("Test td1s spool");
      const prefix = type === "td1s" ? "scanner" : "nix-filament";
      await page.locator(type === "td1s" ? "#scanner-start" : "#nix-filament-capture").click();
      await page.locator(`#${prefix}-save:not([disabled])`).click();
      await page.getByText(/The measurement is saved, but Brand and Material could not be saved/).waitFor();
      assert.equal(saves, i + 1);
      failDetails = false;
      const started = new Promise(resolve => { startedDetails = resolve; });
      await page.locator(`#${prefix}-save`).click();
      await started;
      await page.keyboard.press("Escape");
      assert.equal(await page.locator(`#${prefix}-dialog`).isVisible(), true);
      releaseDetails();
      startedDetails = undefined;
      await page.locator(`#${prefix}-dialog`).waitFor({ state: "hidden" });
      assert.equal(await page.locator("#filament-name").inputValue(), `Test ${type} spool`);
      assert.equal(await page.locator("#filament-hex").inputValue(), measurement.hex);
      assert.equal(scans, i + 1, "Retry must not scan again");
      assert.equal(saves, i + 1, "Retry must not duplicate the saved reading");
      // A fresh page and actual library API must recover the entered metadata.
      await page.reload();
      await page.locator("#local-filaments-open").click();
      await page.getByRole("button", { name: `Edit details for Test ${type} spool`, exact: true }).click();
      assert.equal(await page.locator("#local-details-material").inputValue(), "ASA");
      assert.equal(await page.locator("#local-details-brand").inputValue(), "Test brand");
      const data = await (await page.request.get(`${url}/api/saved-measurements`)).json();
      const saved = data.entries.find(e => e.id === measurement.id);
      assert.equal(saved.palette_values.hex, measurement.hex);
      assert.deepEqual(saved.palette_values.lab, measurement.lab);
      assert.equal(saved.palette_values.td_mm, measurement.td_mm);
    }
    assert.equal(patches, 8);
    assert.deepEqual(errors, []);
    console.log("New Nix and TD1S local filaments retain details after reload; failed details saves retry without rescanning.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
