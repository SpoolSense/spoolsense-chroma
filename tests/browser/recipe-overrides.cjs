// Start a local Chroma server with the bundled OrcaSlicer profiles.
// With Playwright installed, run `node tests/browser/recipe-overrides.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { join } = require("node:path");
const { chromium } = require("playwright");

function deferred() {
  let resolve;
  const promise = new Promise((release) => { resolve = release; });
  return { promise, resolve };
}

function waitForResponse(page, endpoint) {
  return page.waitForResponse((response) => response.url().endsWith(`/api/${endpoint}`));
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const arrived = deferred();
    const delivery = deferred();
    const staleArrived = deferred();
    const staleDelivery = deferred();
    let rejectOverride = true;
    let holdOverride = false;
    let requests = 0;
    await page.route("**/api/solve", async (route) => {
      requests += 1;
      if (rejectOverride && route.request().postDataJSON().overrides) {
        rejectOverride = false;
        arrived.resolve();
        await delivery.promise;
        return route.fulfill({ status: 503, json: { detail: "Recipe calculation unavailable." } });
      }
      if (holdOverride && route.request().postDataJSON().overrides) {
        holdOverride = false;
        staleArrived.resolve();
        await staleDelivery.promise;
      }
      return route.continue();
    });
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    const rows = page.locator("#recipes tr");
    await rows.first().waitFor();
    await page.locator("#advanced-toggle").click();
    const [first, second] = await rows.locator("th .hex").allTextContents();
    const dialog = page.getByRole("dialog", { name: "Edit recipe" });
    const edit = (hex) => page.getByRole("button", { name: `Edit recipe for ${hex}`, exact: true });
    const select = (index) => dialog.getByLabel(`Filament ${index}`);
    const share = (index) => dialog.getByLabel(`Share ${index} (%)`);
    const apply = dialog.getByRole("button", { name: "Apply recipe" });
    const planButton = page.getByRole("button", { name: /Recipe JSON/ });
    const automatic = dialog.getByRole("button", { name: "Use automatic recipe" });
    const error = dialog.getByRole("alert");
    const draft = { indices: [0, 2, 4], ratios: [0.31, 0.28, 0.41] };

    await edit(first).click();
    assert.match(await select(1).locator("option").nth(1).textContent(), /Slot 1 · Cyan/);
    assert.equal(await automatic.isVisible(), false);
    for (const [index, slot] of draft.indices.entries()) {
      await select(index + 1).selectOption(String(slot));
      await share(index + 1).fill(String(Math.round(draft.ratios[index] * 100)));
    }
    await select(2).selectOption("0");
    await apply.click();
    assert.match(await error.textContent(), /distinct filament slots/);
    await select(2).selectOption("2");
    await share(2).fill("9");
    await apply.click();
    assert.match(await error.textContent(), /10% to 100%/);
    await share(2).fill("28.5");
    await apply.click();
    assert.match(await error.textContent(), /whole percentage/);
    await share(2).fill("29");
    await apply.click();
    assert.match(await error.textContent(), /must add to 100%/);
    assert.equal(requests, 1);
    await share(2).fill("28");
    await apply.click();
    await arrived.promise;
    assert.equal(await page.locator("#download").isDisabled(), true);
    assert.equal(await page.locator("#convert").isDisabled(), true);
    assert.equal(await page.locator("#download-swatches").isDisabled(), true);
    await page.keyboard.press("Escape");
    assert.equal(await dialog.isVisible(), true);
    delivery.resolve();
    await error.getByText("Recipe calculation unavailable.").waitFor();
    assert.equal(await share(2).inputValue(), "28");
    const [solution] = await Promise.all([waitForResponse(page, "solve"), apply.click()]);
    assert.equal(solution.status(), 200);
    assert.deepEqual(solution.request().postDataJSON().overrides, { [first]: draft });
    const [prediction] = (await solution.json()).recipes;
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await edit(first).evaluate((button) => button === document.activeElement), true);
    assert.match(await rows.first().textContent(), /Slot 1 · 31%.*Slot 3 · 28%.*Slot 5 · 41%.*Manual/);
    assert.match(await rows.first().locator("td .hex").textContent(), new RegExp(prediction.predicted_hex));

    await edit(second).click();
    await select(1).selectOption("3");
    await share(1).fill("100");
    await select(2).selectOption("");
    await select(3).selectOption("");
    await apply.click();
    await dialog.waitFor({ state: "hidden" });
    const pure = { indices: [3], ratios: [1] };
    const [download] = await Promise.all([page.waitForEvent("download"), planButton.click()]);
    const plan = JSON.parse(await readFile(await download.path(), "utf8"));
    assert.equal(plan.step_percent, 10);
    assert.equal(plan.recipes[0].overridden, true);
    assert.equal(plan.recipes[1].overridden, true);
    assert.equal(plan.recipes[2].overridden, false);
    assert.deepEqual(plan.recipes[0].mix, draft.indices.map((slot, index) => ({ slot: slot + 1, ratio: draft.ratios[index] })));

    await page.locator("#conversion-slicer").selectOption("orca");
    await rows.nth(1).getByRole("checkbox").uncheck();
    const [swatches, swatchDownload] = await Promise.all([
      waitForResponse(page, "swatches"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download test swatches" }).click(),
    ]);
    assert.equal(swatches.status(), 200);
    assert.deepEqual(swatches.request().postDataJSON().overrides, { [first]: draft });
    assert.equal(await swatchDownload.failure(), null);
    const [conversion, conversionDownload] = await Promise.all([
      waitForResponse(page, "convert"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(conversion.status(), 200);
    const settings = JSON.parse(conversion.request().postData().match(/name="settings"\r\n\r\n([^\r\n]+)/)[1]);
    assert.deepEqual(settings.overrides, { [first]: draft, [second]: pure });
    assert.equal(await conversionDownload.failure(), null);

    await edit(first).click();
    const [reverted] = await Promise.all([waitForResponse(page, "solve"), automatic.click()]);
    assert.deepEqual(reverted.request().postDataJSON().overrides, { [second]: pure });
    await dialog.waitFor({ state: "hidden" });
    assert.doesNotMatch(await rows.first().textContent(), /Manual/);
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.getByLabel("Name", { exact: true }).fill("Current cyan");
    const [palette] = await Promise.all([
      waitForResponse(page, "solve"),
      page.getByRole("button", { name: "Use filament" }).click(),
    ]);
    assert.equal(palette.request().postDataJSON().overrides, undefined);
    await edit(first).click();
    await apply.click();
    await dialog.waitFor({ state: "hidden" });
    await edit(second).click();
    holdOverride = true;
    await apply.click();
    await staleArrived.promise;
    const [model] = await Promise.all([
      waitForResponse(page, "solve"),
      page.locator("#file").setInputFiles(join(__dirname, "../../examples/color-test/chroma-color-reference.3mf")),
    ]);
    assert.equal(model.request().postDataJSON().overrides, undefined);
    await rows.first().waitFor();
    const [stale] = await Promise.all([
      waitForResponse(page, "solve"),
      Promise.resolve().then(staleDelivery.resolve),
    ]);
    assert.equal(stale.status(), 200);
    await stale.finished();
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.equal(await dialog.isVisible(), false);
    assert.equal(await rows.getByText("Manual", { exact: true }).count(), 0);
    assert.deepEqual(errors, []);
    console.log("Recipe override browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
