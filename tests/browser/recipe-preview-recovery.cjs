const assert = require("node:assert/strict");
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    await page.goto(process.env.CHROMA_BROWSER_URL);
    const row = page.locator("#recipes tr").first();
    await row.waitFor();
    await page.locator("#advanced-toggle").click();
    await row.getByRole("button", { name: /^Edit recipe/ }).click();
    await page.locator("#recipe-slot-3").selectOption("");
    await page.locator("#recipe-slot-2").selectOption("");
    await page.locator("#recipe-slot-1").selectOption("0");
    await page.locator("#recipe-share-1").fill("100");
    await page.locator("#recipe-apply").click();
    await page.waitForFunction(() => !document.querySelector("#recipe-dialog").open);
    await row.getByRole("button", { name: /^Edit recipe/ }).click();
    await page.route("**/api/solve", route => route.fulfill({ status: 503, json: { detail: "Temporary solve failure" } }));
    for (const button of ["recipe-apply", "recipe-revert"]) {
      await page.locator("#recipe-share-1").fill("90");
      const descriptions = (await page.locator("#recipe-share-1").getAttribute("aria-describedby")).split(/\s+/);
      assert.ok(descriptions.includes("recipe-share-total") && descriptions.includes("recipe-error"));
      assert.equal(await page.locator("#recipe-share-1").getAttribute("aria-invalid"), "true");
      await page.locator("#recipe-share-1").fill("100");
      await page.locator(`#${button}`).click();
      await page.waitForFunction(() => document.querySelector("#recipe-error").textContent.includes("Temporary solve failure"));
      await page.waitForFunction(() => document.querySelector("#recipe-preview-status").textContent.startsWith("Predicted ΔE"));
      assert.equal(await page.locator("#recipe-dialog").evaluate(d => d.open), true);
      assert.ok(await page.locator("#recipe-preview code").textContent());
      assert.equal(await page.locator(`#${button}`).isEnabled(), true);
    }
    console.log("Apply/revert failure restores the recipe preview; invalid shares reference both error descriptions.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
