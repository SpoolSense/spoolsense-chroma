const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const entries = ["raw_filament", "printed_sample"].map((sample_type, i) => ({
      id: `fixture-${i}`, label: `Test spool ${i}`, sample_type,
      measured_at: "2026-12-15T12:00:00+00:00",
      palette_values: { hex: "#008855", lab: [48, -38, 21], lab_provenance: "measured", td_mm: i ? null : 4.2 },
    }));
    let failSave = false;
    let saves = 0;
    let holdSave = false;
    let releaseSave;
    let saveStarted;
    await page.route("**/api/saved-measurements?*", route => route.fulfill({ json: { entries, total: 2 } }));
    await page.route("**/api/saved-measurements/*/details", async route => {
      saves++;
      if (failSave) return route.fulfill({ status: 503, json: { detail: "Filament details could not be saved" } });
      if (holdSave) await new Promise(resolve => {
        releaseSave = resolve;
        saveStarted();
      });
      const entry = entries.find(e => route.request().url().endsWith(`/${e.id}/details`));
      entry.details = route.request().postDataJSON();
      return route.fulfill({ json: entry.details });
    });
    await page.goto(process.env.CHROMA_BROWSER_URL);
    await page.locator("#recipes tr").first().waitFor();
    for (let i = 0; i < entries.length; i++) {
      // Edit through the toolbar, then load through the filament chooser.
      await page.locator("#local-filaments-open").click();
      await page.getByRole("button", { name: `Edit details for Test spool ${i}`, exact: true }).click();
      await page.locator("#local-details-material").fill("ASA");
      await page.locator("#local-details-brand").fill("Example brand");
      if (i === 0) {
        failSave = true;
        await page.locator("#local-details-save").click();
        await page.getByText("Filament details could not be saved", { exact: true }).waitFor();
        assert.equal(await page.locator("#local-details-material").inputValue(), "ASA");
        failSave = false;
      }
      holdSave = true;
      const started = new Promise(resolve => { saveStarted = resolve; });
      await page.locator("#local-details-save").click();
      await started;
      for (const id of ["local-details-close", "local-details-material", "local-details-brand", "local-details-save"]) {
        assert.equal(await page.locator(`#${id}`).isDisabled(), true);
      }
      await page.keyboard.press("Escape");
      assert.equal(await page.locator("#local-details-dialog").isVisible(), true);
      holdSave = false;
      releaseSave();
      await page.locator("#local-details-dialog").waitFor({ state: "hidden" });
      await page.getByRole("button", { name: `Edit details for Test spool ${i}`, exact: true }).click();
      assert.equal(await page.locator("#local-details-material").inputValue(), "ASA");
      await page.locator("#local-details-material").fill("ABS");
      await page.locator("#local-details-close").click(); // Cancel must not save.
      await page.locator("#saved-measurements-close").click();
      await page.locator("#add-slot").click();
      await page.locator("#choose-saved-measurement").click();
      await page.locator("#saved-measurements-results .catalogue-option").nth(i).click();
      assert.equal(await page.locator("#filament-material").inputValue(), "ASA");
      assert.equal(await page.locator("#filament-brand").inputValue(), "Example brand");
      assert.equal(await page.locator("#filament-hex").inputValue(), "#008855");
      assert.equal(await page.locator("#filament-td").inputValue(), i ? "" : "4.2");
      await page.locator("#close-dialog").click();
    }
    assert.equal(saves, 3);
    await page.reload();
    await page.locator("#local-filaments-open").click();
    await page.getByRole("button", { name: "Edit details for Test spool 0", exact: true }).click();
    assert.equal(await page.locator("#local-details-material").inputValue(), "ASA");
    assert.equal(await page.locator("#local-details-dialog").evaluate(e => e.scrollWidth <= e.clientWidth), true);
    await page.screenshot({ path: `${process.env.CHROMA_BROWSER_ARTIFACTS}/local-details-mobile.png` });
    await page.setViewportSize({ width: 1400, height: 900 });
    await page.screenshot({ path: `${process.env.CHROMA_BROWSER_ARTIFACTS}/local-details-desktop.png` });
    assert.deepEqual(errors, []);
    console.log("Local filament details: edit, retry, cancel, reload and both scanner types passed");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
