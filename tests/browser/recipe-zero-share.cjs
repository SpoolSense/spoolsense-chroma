const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    const row = page.locator("#recipes tr").first();
    await row.waitFor();
    await page.locator("#advanced-toggle").click();
    await row.getByRole("button", { name: /^Edit recipe/ }).click();
    await page.locator("#recipe-slot-3").selectOption("");
    await page.locator("#recipe-slot-1").selectOption("0");
    await page.locator("#recipe-share-1").fill("0");
    await page.locator("#recipe-slot-2").selectOption("1");
    const previewResponse = page.waitForResponse(r => r.url().endsWith("/api/recipe-preview"));
    await page.locator("#recipe-share-2").fill("100");
    const response = await previewResponse;
    const sent = response.request().postDataJSON();
    assert.equal(Object.keys(sent.overrides).length, 1);
    const hex = Object.keys(sent.overrides)[0];
    assert.deepEqual(sent.overrides[hex], { indices: [1], ratios: [1] });
    const preview = await response.json();
    await page.waitForFunction(color => document.querySelector("#recipe-preview code")?.textContent === color,
      preview.recipes[0].predicted_hex);
    const solveResponse = page.waitForResponse(r => r.url().endsWith("/api/solve"));
    await page.locator("#recipe-apply").click();
    const solved = await solveResponse;
    assert.deepEqual(solved.request().postDataJSON().overrides[hex], { indices: [1], ratios: [1] });
    await page.waitForFunction(() => !document.querySelector("#recipe-dialog").open);
    await row.getByRole("button", { name: /^Edit recipe/ }).click();
    assert.equal(await page.locator("#recipe-slot-1").inputValue(), "1");
    assert.equal(await page.locator("#recipe-share-1").inputValue(), "100");
    assert.equal(await page.locator("#recipe-slot-2").inputValue(), "");
    // Zero is unused even when that row names the same slot as the active row.
    await page.locator("#recipe-slot-2").selectOption("1");
    const duplicateZero = page.waitForResponse(r => r.url().endsWith("/api/recipe-preview"));
    await page.locator("#recipe-share-2").fill("0");
    assert.deepEqual((await duplicateZero).request().postDataJSON().overrides[hex], { indices: [1], ratios: [1] });
    // Empty, fractional, negative and sub-minimum shares remain invalid.
    await page.locator("#recipe-slot-2").selectOption("0");
    for (const [first, second] of [["100", ""], ["95", "5"], ["90.5", "9.5"], ["110", "-10"], ["0", "0"]]) {
      await page.locator("#recipe-share-1").fill(first);
      await page.locator("#recipe-share-2").fill(second);
      await page.locator("#recipe-apply").click();
      assert.equal(await page.locator("#recipe-dialog").evaluate(d => d.open), true);
      assert.notEqual(await page.locator("#recipe-error").textContent(), "");
      assert.equal(await page.locator("#recipe-preview code").count(), 0);
    }
    assert.deepEqual(errors, []);
    console.log("Zero-share rows omitted from preview and apply; single-color reopening and invalid-share checks passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
