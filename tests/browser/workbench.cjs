// Start the app with `python -m uvicorn spoolsense_chroma.app:app`.
// With Playwright installed, run `node tests/browser/workbench.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { join } = require("node:path");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Emulation.setEmulatedVisionDeficiency", { type: "deuteranopia" });

    await page.route("**/api/filaments?*", (route) => route.fulfill({
      json: {
        total: 1,
        entries: [{
          name: "Measured teal fixture",
          manufacturer: "Test brand",
          material: "PLA",
          hex: "#4090AE",
          lab: [55, -35, -12],
          origin: "manual",
        }],
      },
    }));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    const rows = page.locator("#recipes tr");
    await rows.first().waitFor();
    await page.locator("#advanced-toggle").click();
    const swatchChecks = rows.getByRole("checkbox");
    const defaults = await swatchChecks.count();
    assert.equal(defaults, 16);
    assert.equal(await page.locator("#recipes input:checked").count(), defaults);
    assert.equal(await rows.nth(11).locator("th .tile-name").textContent(), "12. Gray");
    assert.equal(await rows.nth(11).locator("th .hex").textContent(), "#808080");
    const rack = join(__dirname, "../../examples/color-test/chroma-color-reference.3mf");
    const [referenceDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("link", { name: "Download reference 3MF" }).click(),
    ]);
    assert.equal(referenceDownload.suggestedFilename(), "chroma-color-reference.3mf");
    assert.deepEqual(await readFile(await referenceDownload.path()), await readFile(rack));
    await swatchChecks.first().uncheck();

    const slot = page.getByRole("button", { name: /^Edit slot 1,/ });
    const hex = page.getByLabel("Hex color");
    const labInputs = ["#lab-l", "#lab-a", "#lab-b"].map((id) => page.locator(id));
    async function applyFilament(expectedLab, expectedHex) {
      const [solve] = await Promise.all([
        page.waitForResponse((response) => response.url().endsWith("/api/solve")),
        page.getByRole("button", { name: "Use filament" }).click(),
      ]);
      assert.equal(solve.status(), 200);
      const [first] = solve.request().postDataJSON().filaments;
      assert.deepEqual(first.lab, expectedLab);
      assert.equal(first.hex, expectedHex);
      await rows.first().waitFor();
      assert.equal(await page.locator("#recipes input:checked").count(), defaults - 1);
      assert.equal(await slot.evaluate((button) => button === document.activeElement), true);
    }

    await slot.click();
    await page.locator("#catalogue-picker summary").click();
    await page.getByRole("button", { name: /Measured teal fixture/ }).click();
    assert.match(await page.locator("#editor-color-source").textContent(), /Local catalogue.*measured CIELAB/);
    await hex.fill("#4090ae");
    await applyFilament([55, -35, -12], "#4090AE");
    assert.match(await slot.textContent(), /Measured CIELAB.*Local catalogue/);

    await slot.click();
    await hex.fill("#F0D036");
    for (const input of labInputs) assert.equal(await input.inputValue(), "");
    assert.match(await page.locator("#editor-color-source").textContent(), /Custom color.*CIELAB values cleared.*hex estimate/);
    await applyFilament(null, "#F0D036");
    assert.match(await slot.textContent(), /Hex estimate.*Custom color/);

    await slot.click();
    await labInputs[1].fill("12");
    await page.getByRole("button", { name: "Use filament" }).click();
    await page.getByRole("alert").getByText(/complete all three measured Lab fields/i).waitFor();
    await labInputs[0].fill("70");
    await labInputs[2].fill("45");
    await applyFilament([70, 12, 45], "#F0D036");
    assert.match(await slot.textContent(), /Measured CIELAB.*Custom color/);

    await page.locator("#file").setInputFiles(rack);
    await page.waitForFunction(() => document.querySelectorAll("#recipes input:checked").length === 16);
    await page.getByText("Poor predicted match", { exact: true }).first().waitFor();
    assert.match(await page.locator("#difference-note").textContent(), /Uncalibrated print estimate/);
    assert.match(await page.locator("#warning-list").textContent(), /Warnings/);

    const targetHexes = await rows.locator("th .hex").allTextContents();
    const [recipeDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /Recipe JSON/ }).click(),
    ]);
    const recipePlan = JSON.parse(await readFile(await recipeDownload.path(), "utf8"));
    assert.equal(recipePlan.mix_model, "yule-nielsen-n3");

    await swatchChecks.nth(1).uncheck();
    await swatchChecks.nth(5).uncheck();
    await page.locator("#conversion-slicer").selectOption("orca");
    const [request, download] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/swatches")).then(async (response) => {
        assert.equal(response.status(), 200, response.ok() ? undefined : await response.text());
        return response.request();
      }),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download test swatches" }).click(),
    ]);
    assert.deepEqual(request.postDataJSON().targets, targetHexes.filter((_, index) => index !== 1 && index !== 5));
    assert.equal(request.postDataJSON().slicer, "orca");
    assert.equal(download.suggestedFilename(), "chroma-test-swatches.zip");
    assert.equal((await readFile(await download.path())).subarray(0, 4).toString("hex"), "504b0304");

    const [converted] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(converted.suggestedFilename(), "chroma-color-reference-ss_chroma.3mf");
    assert.equal(await converted.failure(), null);

    await page.getByRole("button", { name: "Load color test" }).click();
    await page.waitForFunction(() => document.querySelector("#model-label")?.textContent.endsWith("Built-in 3MF"));
    await rows.first().waitFor();
    assert.equal(await page.locator("#capacity").textContent(), "5 / 16");
    for (let slotNumber = 6; slotNumber <= 9; slotNumber += 1) {
      await page.getByRole("button", { name: "Add filament" }).click();
      await page.getByLabel("Name", { exact: true }).fill(`Fixture filament ${slotNumber}`);
      await hex.fill(`#${(0x314159 * slotNumber).toString(16).slice(-6).toUpperCase()}`);
      const [solve] = await Promise.all([
        page.waitForResponse((response) => response.url().endsWith("/api/solve")),
        page.getByRole("button", { name: "Use filament" }).click(),
      ]);
      assert.equal(solve.status(), 200);
      assert.equal(solve.request().postDataJSON().filaments.length, slotNumber);
      await rows.first().waitFor();
    }
    assert.equal(await page.locator("#capacity").textContent(), "9 / 16");
    const [builtInConversion] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(builtInConversion.suggestedFilename(), "chroma-color-reference-ss_chroma.3mf");
    assert.equal(await builtInConversion.failure(), null);

    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);

    await page.route("**/api/demo", async (route) => {
      const response = await route.fetch();
      const demo = await response.json();
      delete demo.reference_test;
      demo.targets = Array.from({ length: 40 }, (_, index) => ({
        hex: `#${(index * 0x040404).toString(16).padStart(6, "0").toUpperCase()}`,
      }));
      await route.fulfill({ response, json: demo });
    }, { times: 1 });
    await page.getByRole("button", { name: "Load color test" }).click();
    await page.waitForFunction(() => document.querySelectorAll("#recipes input").length === 40);
    assert.equal(await page.locator("#recipes input:checked").count(), 12);
    for (let index = 12; index < 36; index += 1) await swatchChecks.nth(index).check();
    assert.equal(await page.locator("#recipes input:checked").count(), 36);
    assert.equal(await swatchChecks.nth(36).isDisabled(), true);
    await swatchChecks.first().uncheck();
    assert.equal(await swatchChecks.nth(36).isEnabled(), true);

    assert.deepEqual(errors, []);
    console.log("Workbench browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
