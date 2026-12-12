// Run against a temporary CHROMA_DB. No physical scanner is used.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#advanced-toggle").click();
    assert.equal(await page.locator("#prediction-mode").inputValue(), "automatic");

    async function solved(action) {
      const [response] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith("/api/solve")), action(),
      ]);
      assert.equal(response.status(), 200, await response.text());
      await page.locator("#recipes tr").first().waitFor();
      return response.json();
    }

    const mode = page.locator("#prediction-mode");
    let result = await solved(() => mode.selectOption("td1s-sidewall"));
    assert(result.recipes.some((r) => r.prediction_source === "color-only-missing-td"));
    const recipes = page.locator("#recipes");
    assert.match(await recipes.textContent(), /Scanner hex only: missing TD/);
    assert.match(await recipes.textContent(), /Same recipe, scanner hex only/);
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    for (const [id, value] of [["lab-l", "55"], ["lab-a", "3"], ["lab-b", "4"]]) {
      await page.locator(`#${id}`).fill(value);
    }
    assert.match(await page.locator("#editor-color-source").textContent(), /TD1S sidewall prediction uses scanner hex and TD/);
    await page.locator("#close-dialog").click();

    result = await solved(() => mode.selectOption("td-experimental"));
    assert.equal(result.prediction.mode, "td-experimental");
    assert(result.recipes.some((r) => r.prediction_source === "color-only-missing-td"));
    assert.match(await recipes.textContent(), /Same recipe, color-based estimate/);
    assert.equal(await page.locator("#palette-advisor").isDisabled(), true);

    for (let slot = 1; slot <= 5; slot++) {
      await page.getByRole("button", { name: new RegExp(`^Edit slot ${slot},`) }).click();
      await page.locator("#filament-td").fill(slot === 4 ? "0.1" : "3");
      result = await solved(() => page.getByRole("button", { name: "Use filament" }).click());
    }
    assert(result.recipes.some((r) => r.prediction_source === "td-experimental"));
    assert(!result.recipes.some((r) => r.prediction_source === "color-only-missing-td"));

    await page.locator("#td-cross-band").fill("0");
    result = await solved(() => page.locator("#td-cross-band").press("Tab"));
    assert.equal(result.prediction.cross_band_fraction, 0);
    for (const recipe of result.recipes) {
      assert.equal(recipe.predicted_hex, recipe.color_only_comparison.predicted_hex);
    }

    await page.locator("#td-path").fill("0");
    await page.locator("#td-path").press("Tab");
    await page.locator("#prediction-settings-error").waitFor();
    assert.equal(await page.locator("#convert").isDisabled(), true);
    await page.locator("#td-path").fill("0.3");
    await solved(() => page.locator("#td-path").press("Tab"));

    const [download] = await Promise.all([
      page.waitForEvent("download"), page.locator("#download").click(),
    ]);
    const exported = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(exported.mix_model, "td-neighbor-v1");
    assert.equal(exported.prediction.effective_path_mm, 0.3);
    assert(exported.recipes.every((r) => r.prediction_source && r.color_only_comparison));
    result = await solved(() => mode.selectOption("color-only"));
    assert.equal(result.mix_model, "yule-nielsen-n3");
    assert.equal(await page.locator("#td-prediction-options").isVisible(), false);
    assert.deepEqual(errors, []);
    console.log("TD prediction browser checks passed.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
