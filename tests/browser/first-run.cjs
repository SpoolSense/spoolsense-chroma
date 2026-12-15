const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/api/config", async route => {
      const response = await route.fetch();
      const config = await response.json();
      config.conversion_targets.bambu.available = false;
      await route.fulfill({ json: config });
    });
    let downloaded = false;
    let attempts = 0;
    await page.route("**/api/catalogue?*", route => route.fulfill({ json: {
      count: downloaded ? 1 : 0, can_sync: true, syncing: false,
    } }));
    await page.route("**/api/catalogue/sync?*", route => {
      attempts++;
      if (attempts === 1) return route.fulfill({ status: 503, json: { detail: "Try again" } });
      downloaded = true;
      return route.fulfill({ json: {} });
    });
    await page.route("**/api/filaments?*", route => route.fulfill({ json: {
      total: downloaded ? 1 : 0,
      entries: downloaded ? [{ name: "Downloaded green", manufacturer: "Test", hex: "#00AA44", material: "PLA" }] : [],
    } }));
    await page.goto(process.env.CHROMA_BROWSER_URL);
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#conversion-slicer").selectOption("bambu");
    assert.match(await page.locator("#conversion-note").textContent(), /CHROMA_BAMBU_PROFILES/);
    await page.locator("#conversion-slicer").selectOption("orca");
    await page.locator("#add-slot").click();
    const download = page.locator("#catalogue-download-button");
    await download.waitFor();
    await download.click();
    await page.getByText(/Could not start the download/).last().waitFor();
    assert.equal(await download.isEnabled(), true);
    await download.click();
    await page.getByRole("button", { name: /Downloaded green/ }).waitFor();
    assert.equal(await page.locator("#catalogue-download").isVisible(), false);
    await page.locator("#close-dialog").click();
    for (let count = 5; count > 1; count--) {
      await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
      await page.locator("#remove-slot").click();
      assert.equal(await page.locator("#palette-slots .slot").count(), count - 1);
    }
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    assert.equal(await page.locator("#remove-slot").isDisabled(), true);
    await page.locator("#close-dialog").click();
    assert.equal(await page.locator("#palette-slots .slot").count(), 1);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
