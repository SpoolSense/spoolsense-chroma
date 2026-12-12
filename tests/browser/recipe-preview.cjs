const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#advanced-toggle").click();
    const row = page.locator("#recipes tr").first();
    const original = await row.textContent();
    await row.getByRole("button", { name: /^Edit recipe/ }).click();
    assert.ok(await page.locator("#recipe-preview code").textContent());
    await page.locator("#recipe-slot-3").selectOption("");
    await page.locator("#recipe-slot-1").selectOption("0");
    await page.locator("#recipe-share-1").fill("80");
    await page.locator("#recipe-slot-2").selectOption("1");
    const updated = page.waitForResponse(r => r.url().endsWith("/api/recipe-preview"));
    await page.locator("#recipe-share-2").fill("20");
    const result = await (await updated).json();
    await page.waitForFunction(hex => document.querySelector("#recipe-preview code")?.textContent === hex,
      result.recipes[0].predicted_hex);
    assert.equal(await row.textContent(), original);
    await page.locator("#recipe-share-1").press("ArrowDown");
    assert.equal(await page.locator("#recipe-share-1").inputValue(), "70");
    assert.equal(await page.locator("#recipe-share-total").textContent(), "Total 90% of 100%");
    assert.equal(await page.locator("#recipe-share-1").getAttribute("aria-invalid"), "true");
    assert.equal(await page.locator("#recipe-share-2").getAttribute("aria-invalid"), "true");
    assert.equal(await page.locator("#recipe-preview code").count(), 0);
    await page.locator("#recipe-share-2").press("ArrowUp");
    assert.equal(await page.locator("#recipe-share-2").inputValue(), "30");
    assert.equal(await page.locator("#recipe-share-1").getAttribute("aria-invalid"), "false");
    await page.locator("#recipe-preview code").waitFor();
    await page.locator("#recipe-close").click();
    assert.equal(await row.textContent(), original);
    assert.deepEqual(errors, []);
    console.log("Live recipe preview, ten-point arrows, invalid totals and cancel preservation passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
