// Run against a temporary CHROMA_DB. This checks saved-input use, not a USB device.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8791");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#advanced-toggle").click();

    async function solved(action) {
      const [response] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith("/api/solve")), action(),
      ]);
      assert.equal(response.status(), 200, await response.text());
      await page.locator("#recipes tr").first().waitFor();
      return response.json();
    }

    let result = await solved(() => page.locator("#prediction-mode").selectOption("td1s-sidewall"));
    assert.equal(result.mix_model, "td1s-layer-v1");
    assert(result.recipes.every((r) => r.prediction_source === "color-only-missing-td"));
    assert.equal(await page.locator("#scanner-prediction-note").isVisible(), true);
    assert.equal(await page.locator("#td-prediction-options").isVisible(), false);

    for (let slot = 1; slot <= 5; slot++) {
      await page.getByRole("button", { name: new RegExp(`^Edit slot ${slot},`) }).click();
      await page.locator("#filament-td").fill(slot === 4 ? "0.1" : "3");
      result = await solved(() => page.getByRole("button", { name: "Use filament" }).click());
    }
    assert(result.recipes.every((r) => r.prediction_source === "td1s-sidewall"));
    assert.equal(result.response_profile, undefined);
    assert.match(await page.locator("#recipes").textContent(), /TD1S sidewall estimate/);

    const [download] = await Promise.all([
      page.waitForEvent("download"), page.locator("#download").click(),
    ]);
    const exported = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(exported.mix_model, "td1s-layer-v1");
    assert.deepEqual(exported.prediction, { mode: "td1s-sidewall" });
    assert.equal(exported.response_profile, undefined);
    assert(exported.recipes.every((r) => r.prediction_source === "td1s-sidewall"));

    const pureButton = page.getByRole("button", { name: /^Use only slot \d+ for / }).first();
    const pureLabel = await pureButton.getAttribute("aria-label");
    const [, slot, target] = pureLabel.match(/^Use only slot (\d+) for (#[0-9A-F]{6})$/);
    const targetIndex = await page.evaluate((hex) => scene.targets.findIndex((t) => t.hex === hex), target);
    result = await solved(() => pureButton.click());
    const selected = result.recipes[targetIndex];
    assert.deepEqual(selected.indices, [Number(slot) - 1]);
    assert.deepEqual(selected.ratios, [1]);
    assert.equal(selected.overridden, true);

    result = await solved(() => page.locator("#prediction-mode").selectOption("color-only"));
    assert.equal(result.mix_model, "yule-nielsen-n3");
    assert.equal(await page.locator("#scanner-prediction-note").isVisible(), false);
    assert.deepEqual(errors, []);
    console.log("Scanner prediction browser checks passed.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
