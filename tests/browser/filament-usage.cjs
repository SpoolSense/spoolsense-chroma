// Start a local Chroma server. This workflow uses the actual recipe and export APIs.
// With Playwright installed, run `node tests/browser/filament-usage.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";

function responseFor(page, endpoint) {
  return page.waitForResponse((response) => response.url().endsWith(`/api/${endpoint}`));
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() => {
      const send = window.fetch.bind(window);
      window.fetch = (path, options) => {
        if (path === "/api/convert") window.conversionSettings = options.body.get("settings");
        return send(path, options);
      };
    });
    const [initial] = await Promise.all([responseFor(page, "solve"), page.goto(url)]);
    await page.locator("#advanced-toggle").click();
    const targets = initial.request().postDataJSON().targets;
    const first = targets[0];
    assert.equal(initial.request().postDataJSON().prefer_fewer_filaments, false);
    const preference = page.getByLabel("Prefer fewer filament slots");
    const tolerance = page.getByLabel("Maximum extra ΔE₀₀ per automatic color");
    const usage = page.locator("#filament-usage");
    const pinning = page.locator("#swatch-pinning-help");
    assert.equal(await preference.isChecked(), false);
    assert.equal(await tolerance.isVisible(), false);
    assert.equal(await pinning.isVisible(), false);

    await page.getByRole("button", { name: `Edit recipe for ${first}` }).click();
    const editor = page.getByRole("dialog", { name: "Edit recipe" });
    await editor.getByLabel("Filament 1").selectOption("0");
    await editor.getByLabel("Filament 2").selectOption("");
    await editor.getByLabel("Filament 3").selectOption("");
    await editor.getByLabel("Share 1 (%)").fill("100");
    await editor.getByRole("button", { name: "Apply recipe" }).click();
    await editor.waitFor({ state: "hidden" });
    const override = { [first]: { indices: [0], ratios: [1] } };

    const [usingPreference] = await Promise.all([responseFor(page, "solve"), preference.check()]);
    assert.equal(usingPreference.status(), 200);
    assert.equal(usingPreference.request().postDataJSON().prefer_fewer_filaments, true);
    assert.equal(usingPreference.request().postDataJSON().max_extra_delta_e, 2);
    assert.deepEqual(usingPreference.request().postDataJSON().overrides, override);
    assert.equal(await tolerance.isVisible(), true);
    await tolerance.fill("6");
    await tolerance.press("Tab");
    assert.equal(await tolerance.inputValue(), "2");
    await page.getByText("Enter a maximum extra ΔE₀₀ from 0 to 5.").waitFor();
    await tolerance.fill("4.25");
    const [withTolerance] = await Promise.all([responseFor(page, "solve"), tolerance.press("Tab")]);
    assert.equal(withTolerance.status(), 200);
    const payload = withTolerance.request().postDataJSON();
    assert.equal(payload.max_extra_delta_e, 4.25);
    assert.deepEqual(payload.overrides, override);
    const result = await withTolerance.json();
    assert.equal(result.filament_usage.preference_enabled, true);
    assert.ok(result.filament_usage.count <= result.filament_usage.baseline_count);
    assert.ok(result.filament_usage.used_slots.includes(1));
    await usage.getByText(/Best individual matches use/).waitFor();
    assert.match(await usage.textContent(), new RegExp(`Uses ${result.filament_usage.count} filament slots?`));

    await page.locator("#conversion-slicer").selectOption("orca");
    const checks = page.locator("#recipes").getByRole("checkbox");
    await checks.nth(1).uncheck();
    assert.equal(await pinning.isVisible(), true);
    const [swatches, swatchDownload] = await Promise.all([
      responseFor(page, "swatches"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download test swatches" }).click(),
    ]);
    assert.equal(swatches.status(), 200);
    const selected = targets.filter((_, index) => index !== 1);
    const swatchSettings = swatches.request().postDataJSON();
    assert.deepEqual(swatchSettings.targets, selected);
    assert.deepEqual(swatchSettings.overrides, Object.fromEntries(selected.map((hex) => {
      const { indices, ratios } = result.recipes[targets.indexOf(hex)];
      return [hex, { indices, ratios }];
    })));
    assert.equal(await swatchDownload.failure(), null);

    const [json] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /Recipe JSON/ }).click(),
    ]);
    const plan = JSON.parse(await readFile(await json.path(), "utf8"));
    assert.deepEqual(plan.filament_usage, result.filament_usage);
    assert.deepEqual(plan.recipes.filter(({ overridden }) => overridden).map(({ target_hex }) => target_hex), [first]);
    const [conversion, converted] = await Promise.all([
      responseFor(page, "convert"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(conversion.status(), 200);
    const settings = JSON.parse(await page.evaluate(() => window.conversionSettings));
    assert.equal(settings.prefer_fewer_filaments, true);
    assert.equal(settings.max_extra_delta_e, 4.25);
    assert.deepEqual(settings.overrides, override);
    assert.equal(await converted.failure(), null);

    const [disabled] = await Promise.all([responseFor(page, "solve"), preference.uncheck()]);
    assert.equal(disabled.request().postDataJSON().prefer_fewer_filaments, false);
    assert.equal(await pinning.isVisible(), false);
    assert.equal(await tolerance.isVisible(), false);
    assert.deepEqual(errors, []);
    console.log("Filament usage browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
