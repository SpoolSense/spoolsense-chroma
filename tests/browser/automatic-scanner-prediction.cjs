// Run against a local test server. Scanner captures and saved readings are mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const readings = ["#369BFF", "#FFFFBF", "#902F85", "#0F161F", "#FFFFFF"].map((hex, index) => ({
      label: `Fixture spool ${index + 1}`,
      measured_at: "2026-12-10T12:00:00+00:00",
      source: "biqu-td1s",
      td1s_device_values: true,
      palette_values: { hex, td_mm: [1.4, 4.1, 3.1, 0, 2.9][index], lab: null, lab_provenance: null },
    }));
    const corrected = { ...readings[0], label: "Corrected reading", td1s_device_values: false };
    const entries = [...readings, corrected];
    await page.route("**/api/saved-measurements?*", (route) => route.fulfill({ json: {
      entries, total: entries.length, offset: 0, limit: 25,
    } }));
    await page.route("**/api/config", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ json: { ...await response.json(), scanner_available: true, saved_measurements_available: true } });
    });

    let capture;
    await page.route("**/api/scanner", (route) => route.fulfill({ json: {
      available: true, devices: [{ id: "fixture", label: "Fixture TD1S" }], simulated: capture.simulated,
    } }));
    await page.route("**/api/scanner/captures", (route) => route.fulfill({ json: capture }));
    await page.route("**/api/scanner/captures/fixture/save", (route) => route.fulfill({ json: {
      measurement: { ...capture.result, id: capture.id }, palette_values: readings[0].palette_values,
    } }));

    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: "fixture" } }));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8791");
    const rows = page.locator("#recipes tr");
    await rows.first().waitFor();
    const selector = page.locator("#prediction-mode");
    const autoNote = page.locator("#automatic-prediction-note");
    const advisor = page.locator("#palette-advisor");
    assert.equal(await selector.inputValue(), "automatic");
    assert.match(await autoNote.textContent(), /Uses your filament colors, including measurements you have applied/);
    assert.equal(await page.locator("#advanced-settings").isVisible(), false);
    assert.equal(await page.locator("#download").isVisible(), false);
    assert.equal(await page.getByRole("button", { name: /^Edit recipe for / }).first().isVisible(), false);

    async function expectSolve(action, mode, selection = "automatic") {
      const [response] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith("/api/solve")), action(),
      ]);
      assert.equal(response.status(), 200, await response.text());
      const request = response.request().postDataJSON();
      assert.equal(request.prediction.mode, mode);
      assert.equal(request.response_profile, undefined);
      assert(request.filaments.every((filament) => !("scannerInput" in filament) && !("td1s_device_values" in filament)));
      assert.equal((await response.json()).prediction.mode, mode);
      await rows.first().waitFor();
      assert.equal(await selector.inputValue(), selection);
    }

    const openSlot = (slot) => page.getByRole("button", { name: new RegExp(`^Edit slot ${slot},`) }).click();
    const apply = () => page.getByRole("button", { name: "Use filament" }).click();
    async function loadReading(slot, reading, mode, selection) {
      await openSlot(slot);
      await page.locator("#choose-saved-measurement").click();
      await page.locator("#saved-measurements-results").getByRole("button", { name: new RegExp(`^${reading.label} `) }).click();
      await page.locator("#filament-material").fill("PLA");
      await expectSolve(apply, mode, selection);
    }

    for (let slot = 1; slot <= readings.length; slot++) {
      await loadReading(slot, readings[slot - 1], slot === readings.length ? "td1s-sidewall" : "color-only");
    }
    assert.match(await autoNote.textContent(), /Automatic is using the TD1S sidewall estimate/);
    assert.match(await rows.first().textContent(), /TD1S sidewall estimate/);
    assert.equal(await advisor.isDisabled(), true);

    await openSlot(1);
    await page.locator("#filament-td").fill("2");
    await expectSolve(apply, "color-only");
    assert.match(await autoNote.textContent(), /Uses your filament colors, including measurements you have applied/);
    assert.equal(await advisor.isEnabled(), true);
    await loadReading(1, readings[0], "td1s-sidewall");
    await openSlot(1);
    await page.locator("#filament-hex").fill("#369BFE");
    await expectSolve(apply, "color-only");
    await loadReading(1, readings[0], "td1s-sidewall");
    await openSlot(1);
    for (const [id, value] of [["lab-l", "55"], ["lab-a", "3"], ["lab-b", "4"]]) {
      await page.locator(`#${id}`).fill(value);
    }
    await expectSolve(apply, "color-only");

    await loadReading(1, corrected, "color-only");
    await page.locator("#advanced-toggle").click();
    assert.equal(await page.locator("#advanced-settings").isVisible(), true);
    assert.equal(await page.locator("#advanced-toggle").getAttribute("aria-expanded"), "true");
    assert.equal(await page.getByRole("button", { name: /^Edit recipe for / }).first().isVisible(), true);
    await expectSolve(() => selector.selectOption("color-only"), "color-only", "color-only");
    await page.locator("#advanced-toggle").click();
    assert.equal(await page.locator("#advanced-settings").isVisible(), false);
    assert.match(await page.locator("#custom-prediction-note").textContent(), /Custom color settings are active/);
    await loadReading(1, readings[0], "color-only", "color-only");
    await page.locator("#advanced-toggle").click();
    await expectSolve(() => selector.selectOption("automatic"), "td1s-sidewall");

    async function useCapture({ simulated = false, calibrated = false, tdOnly = false, expected }) {
      const values = readings[0].palette_values;
      capture = {
        id: "fixture", token: "fixture-token", state: "complete", simulated, scope_id: "local:Fixture spool 1",
        result: {
          ...values, stability: "stable", sample_count: 3,
          source: simulated ? "simulated-td1s" : "biqu-td1s",
          raw_data: calibrated ? { device_calibration: { input: { name: "Fixture correction" } }, device_reported: values } : { simulated },
        },
      };
      await openSlot(1);
      await page.getByRole("button", { name: "Measure filament" }).click();
      await page.locator("#scanner-spool").fill("Fixture spool 1");
      await page.getByRole("button", { name: "Start capture" }).click();
      await page.locator("#scanner-save").waitFor();
      if (tdOnly) await page.locator("#scanner-apply-values").selectOption("td-only");
      await page.locator("#scanner-save").click();
      await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
      await expectSolve(apply, expected);
    }

    await useCapture({ tdOnly: true, expected: "color-only" });
    await useCapture({ expected: "td1s-sidewall" });
    await useCapture({ calibrated: true, expected: "color-only" });
    await useCapture({ expected: "td1s-sidewall" });
    await useCapture({ simulated: true, expected: "color-only" });
    assert.deepEqual(errors, []);
    console.log("Automatic scanner prediction passed for saved readings, live captures, manual edits, and explicit method selection.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
