// Run against an isolated server with the bundled Orca profiles.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8003";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url);
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#conversion-slicer").selectOption("orca");
    await page.locator("#recipes .recipe-sample").nth(15).waitFor();
    const all = page.locator("#download-color-samples");
    assert.equal(await all.isVisible(), true);
    assert.equal(await page.locator("#advanced-toggle").getAttribute("aria-expanded"), "false");
    assert.equal(await page.locator("#recipes .recipe-sample").count(), 16);
    assert.equal(await all.evaluate(el => el.parentElement === document.querySelector("#convert").parentElement), true);
    // The all-colors download ignores the optional subset checkboxes.
    await page.locator("#advanced-toggle").click();
    await page.locator("#recipes input").first().uncheck();
    await page.locator("#advanced-toggle").click();
    const expected = await page.evaluate(() => Object.fromEntries(scene.targets.map(({hex}, i) =>
      [hex, { indices: solution.recipes[i].indices, ratios: solution.recipes[i].ratios }])));
    async function download(button) {
      const [response, file] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith("/api/color-samples")),
        page.waitForEvent("download"), button.click(),
      ]);
      assert.equal(response.status(), 200, await response.text());
      assert.equal(await file.failure(), null);
      return { body: response.request().postDataJSON(), file };
    }
    const batch = await download(all);
    assert.equal(batch.file.suggestedFilename(), "chroma-color-samples.3mf");
    assert.deepEqual(batch.body.overrides, expected);
    assert.equal(batch.body.targets.length, 16);
    const hex = batch.body.targets[0];
    const one = page.getByRole("button", { name: `Download sample for ${hex}`, exact: true });
    const single = await download(one);
    assert.deepEqual(single.body.targets, [hex]);
    assert.deepEqual(single.body.overrides, { [hex]: expected[hex] });
    assert.equal(single.file.suggestedFilename(), `chroma-color-sample-${hex.slice(1)}.3mf`);
    // A recipe edit must appear in the next sample, not the previous automatic mix.
    await page.locator("#advanced-toggle").click();
    await page.getByRole("button", { name: `Edit recipe for ${hex}`, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Edit recipe" });
    await dialog.getByLabel("Filament 1").selectOption("0");
    await dialog.getByLabel("Share 1 (%)").fill("70");
    await dialog.getByLabel("Filament 2").selectOption("1");
    await dialog.getByLabel("Share 2 (%)").fill("30");
    await dialog.getByLabel("Filament 3").selectOption("");
    await dialog.getByRole("button", { name: "Apply recipe" }).click();
    await dialog.waitFor({ state: "hidden" });
    const edited = await download(one);
    assert.deepEqual(edited.body.overrides[hex], { indices: [0, 1], ratios: [0.7, 0.3] });
    await page.route("**/api/color-samples", route => route.fulfill({ status: 503, json: { detail: "Sample export unavailable." } }), { times: 1 });
    await one.click();
    await page.getByText("Sample export unavailable.", { exact: true }).waitFor();
    assert.equal(await all.isEnabled(), true);
    assert.equal(await one.isEnabled(), true);
    // All colors stay included beyond the one-plate limit.
    await page.route("**/api/demo", async route => {
      const response = await route.fetch();
      const demo = await response.json();
      delete demo.reference_test;
      demo.targets = Array.from({ length: 40 }, (_, i) => ({hex: `#${(i * 1024).toString(16).padStart(6, "0").toUpperCase()}`}));
      await route.fulfill({ json: demo });
    }, { times: 1 });
    await page.getByRole("button", { name: "Load color test", exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll("#recipes tr").length === 40);
    const multiple = await download(all);
    assert.equal(multiple.body.targets.length, 40);
    assert.equal(multiple.file.suggestedFilename(), "chroma-color-samples.zip");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.deepEqual(errors, []);
    console.log("All-color and individual sample downloads, manual recipes, retry, multi-plate export and mobile layout passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
