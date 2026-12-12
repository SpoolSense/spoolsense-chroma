const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#conversion-slicer").selectOption("orca");
    const row = page.locator("#recipes tr").first();
    const hex = await row.locator("th .hex").textContent();
    assert.equal(await row.getByRole("button", { name: `Download sample for ${hex}`, exact: true }).isVisible(), true);
    const coupon = row.getByRole("button", { name: `Download coupon for ${hex}`, exact: true });
    const expectedRecipe = { indices: [0, 1, 3], ratios: [0.4, 0.5, 0.1] };
    await page.locator("#advanced-toggle").click();
    await row.getByRole("button", { name: `Edit recipe for ${hex}`, exact: true }).click();
    const editor = page.getByRole("dialog", { name: "Edit recipe" });
    for (const [index, slot] of expectedRecipe.indices.entries()) {
      await editor.getByLabel(`Filament ${index + 1}`).selectOption(String(slot));
      await editor.getByLabel(`Share ${index + 1} (%)`).fill(String(expectedRecipe.ratios[index] * 100));
    }
    await editor.getByRole("button", { name: "Apply recipe", exact: true }).click();
    await editor.waitFor({ state: "hidden" });
    let attempts = 0;
    let fail = true;
    await page.route("**/api/coupon", async route => {
      const body = route.request().postDataJSON();
      assert.deepEqual(body.targets, [hex]);
      assert.deepEqual(body.overrides, { [hex]: expectedRecipe });
      attempts += 1;
      if (fail) { fail = false; return route.fulfill({ status: 503, json: { detail: "Busy. Retry." } }); }
      return route.continue();
    });
    await coupon.click();
    await page.waitForFunction(() => document.body.textContent.includes("Busy. Retry."));
    await page.waitForFunction(() => !document.querySelector(".recipe-sample").disabled);
    const [download] = await Promise.all([page.waitForEvent("download"), coupon.click()]);
    assert.equal(download.suggestedFilename(), `chroma-coupon-${hex.slice(1)}.3mf`);
    await download.delete();
    assert.equal(attempts, 2);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    console.log("Individual fixture coupon download, exact recipe request, retry and mobile layout passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
