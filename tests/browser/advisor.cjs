// Start a local Chroma server. The advisor report is mocked.
// With Playwright installed, run `node tests/browser/advisor.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";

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
    const original = deferred();
    const requests = [];
    const recommendation = {
      name: "Fixture pale gold", manufacturer: "Fixture brand", material: "PLA", hex: "#EBC357",
      lab: [78, 4, 52], lab_provenance: "measured", td_mm: 3.5,
    };
    await page.route("**/api/config", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...await response.json(), max_filaments: 6 } });
    });
    await page.route("**/api/advisor", async (route) => {
      const settings = route.request().postDataJSON();
      const index = requests.push(settings);
      if (index === 1) await original.promise;
      if (index === 3) return route.fulfill({ status: 422, json: { detail: "The selected catalogue is empty." } });
      return route.fulfill({ json: {
        baseline: { weighted_mean_delta_e: 12.5, worst_delta_e: 32 },
        source: settings.source, scanned: 10, catalogue_matches: 15, eligible: 6, evaluated: 2, shortlist_limit: 2,
        weighting: "surface_area",
        warnings: ["Recommendations are predicted estimates.", "Check physical printer capacity before adding a spool."],
        results: index === 4 ? [] : [{
          id: index, origin: "manual", filament: index === 1 ? { ...recommendation, name: "Stale fixture result" } : recommendation,
          after: { weighted_mean_delta_e: 8.25, worst_delta_e: 20 },
        }],
      } });
    });
    const [scene] = await Promise.all([waitForResponse(page, "demo"), page.goto(url)]);
    const { targets } = await scene.json();
    const source = page.locator("#catalogue-database");
    const advisor = page.getByRole("button", { name: "Find an extra color" });
    const dialog = page.getByRole("dialog", { name: "Find an extra color" });
    const close = dialog.getByRole("button", { name: "Close palette advisor" });
    const add = dialog.getByRole("button", { name: `Add to palette: ${recommendation.name}` });
    const slots = page.locator("#palette-slots .slot");
    const editor = page.getByRole("button", { name: /^Edit slot 1,/ });
    const useFilament = page.getByRole("button", { name: "Use filament" });
    await editor.click();
    await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).fill("PETG");
    await useFilament.click();
    assert.equal(await advisor.isDisabled(), true);
    assert.equal(await page.getByText("Use one material throughout the palette to compare extra colors.").isVisible(), true);
    await editor.click();
    await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).fill("PLA");
    await useFilament.click();
    await page.locator("#advanced-toggle").click();
    const color = targets[0].hex;
    await page.getByRole("button", { name: `Edit recipe for ${color}` }).click();
    const recipe = page.getByRole("dialog", { name: "Edit recipe" });
    await recipe.getByRole("button", { name: "Apply recipe" }).click();
    await recipe.waitFor({ state: "hidden" });
    assert.deepEqual(requests, []);

    await advisor.click();
    await dialog.getByText("Comparing catalogue colors…").waitFor();
    await page.keyboard.press("Escape");
    await advisor.click();
    await add.waitFor();
    const [late] = await Promise.all([
      waitForResponse(page, "advisor"),
      Promise.resolve().then(original.resolve),
    ]);
    await late.finished();
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.equal(await dialog.getByText("Stale fixture result").count(), 0);
    assert.equal(await slots.count(), 5);
    assert.equal(requests.length, 2);
    assert.equal(requests[1].source, await source.inputValue());
    assert.deepEqual(requests[1].targets, targets.map(({ hex }) => hex));
    assert.deepEqual(requests[1].areas, targets.map(({ area }) => area));
    assert.deepEqual(Object.keys(requests[1].overrides), [color]);
    assert.match(await dialog.locator("#palette-advisor-status").textContent(), /10 of 15.*2 of 6.*shortlist limit 2/);
    assert.match(await dialog.locator(".advisor-option").textContent(), /Fixture brand.*#EBC357.*Measured CIELAB.*Local catalogue.*12\.50 → 8\.25.*32\.00 → 20\.00/);
    assert.equal(await dialog.getByText("Check physical printer capacity before adding a spool.").isVisible(), true);
    assert.match(await dialog.locator("#palette-advisor-warnings").textContent(), /Adding a filament resets manual recipes/);

    await source.selectOption(requests[1].source === "ofd" ? "filamentcolors" : "ofd", { force: true });
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await slots.count(), 5);
    await advisor.click();
    await dialog.getByText("The selected catalogue is empty.").waitFor();
    assert.equal(await add.count(), 0);
    assert.equal(await slots.count(), 5);
    await close.click();

    await advisor.click();
    await dialog.getByText(/No predicted improvement in the shortlist/).waitFor();
    assert.equal(await add.count(), 0);
    assert.equal(await slots.count(), 5);
    await close.click();

    await advisor.click();
    const [updated] = await Promise.all([waitForResponse(page, "solve"), add.click()]);
    assert.equal(updated.status(), 200);
    const payload = updated.request().postDataJSON();
    assert.deepEqual(payload.filaments.at(-1), recommendation);
    assert.equal(payload.overrides, undefined);
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await slots.count(), 6);
    assert.equal(await slots.last().evaluate((button) => button === document.activeElement), true);
    assert.equal(await advisor.isDisabled(), true);
    assert.equal(await page.getByText("Remove a filament to compare another color. Chroma supports 6 slots.").isVisible(), true);
    assert.equal(await page.getByRole("button", { name: /Add filament/ }).isDisabled(), true);
    assert.deepEqual(errors, []);
    console.log("Palette advisor browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
