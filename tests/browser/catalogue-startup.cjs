const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  let releaseConfig;
  const configGate = new Promise(resolve => { releaseConfig = resolve; });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/api/config", async route => {
      const response = await route.fetch();
      await configGate;
      await route.fulfill({ response });
    });
    await page.route("**/api/catalogue?*", route => route.fulfill({ json: {
      count: 0, can_sync: true, syncing: false,
    } }));
    await page.route("**/api/filaments?*", route => route.fulfill({ json: { total: 0, entries: [] } }));
    await page.goto(process.env.CHROMA_BROWSER_URL, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.locator("#catalogue-picker summary").click();
    assert.equal(await page.locator("#catalogue-database").inputValue(), "");
    releaseConfig();
    await page.locator("#catalogue-download-button").waitFor({ timeout: 5000 });
    assert.match(await page.locator("#catalogue-download-status").textContent(), /No swatches/);
    assert.equal(await page.locator("#catalogue-download-button").isEnabled(), true);
    await page.locator("#close-dialog").click();
    let statusAttempts = 0;
    await page.route("**/api/catalogue?*", route => {
      statusAttempts++;
      return statusAttempts === 1
        ? route.fulfill({ status: 503, json: { detail: "Temporarily unavailable" } })
        : route.fulfill({ json: { count: 0, can_sync: true, syncing: false } });
    });
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.locator("#catalogue-picker summary").click();
    await page.locator("#catalogue-status-retry").waitFor();
    assert.match(await page.locator("#catalogue-download-status").textContent(), /Could not check.*Temporarily unavailable/);
    assert.equal(await page.locator("#catalogue-download-button").isVisible(), false);
    await page.locator("#catalogue-status-retry").click();
    await page.locator("#catalogue-download-button").waitFor();
    assert.equal(statusAttempts, 2);
    assert.equal(await page.locator("#catalogue-status-retry").isVisible(), false);
    await page.locator("#close-dialog").click();
    let finishEmptySearch;
    const emptySearch = new Promise(resolve => { finishEmptySearch = resolve; });
    let searches = 0;
    await page.route("**/api/filaments?*", async route => {
      searches++;
      await route.fulfill({ json: searches === 1
        ? { total: 0, entries: [] }
        : { total: 1, entries: [{ name: "Freshly downloaded green", manufacturer: "Test", hex: "#00AA44", material: "PLA" }] },
      });
      finishEmptySearch();
    });
    await page.route("**/api/catalogue?*", async route => {
      await emptySearch;
      await route.fulfill({ json: { count: 1, can_sync: true, syncing: false } });
    });
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.locator("#catalogue-picker summary").click();
    await page.getByRole("button", { name: /Freshly downloaded green/ }).waitFor({ timeout: 5000 });
    assert.equal(searches, 2);
    assert.deepEqual(errors, []);
  } finally {
    releaseConfig();
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
