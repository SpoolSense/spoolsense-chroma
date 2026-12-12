// Run against a local test server. All measurement responses are fixtures.
// CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE and NODE_PATH may be overridden.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const entries = Array.from({ length: 27 }, (_, i) => ({
      id: `fixture-${i}`, scope_id: `local:Saved spool ${i}`, label: `Saved spool ${i}`,
      measured_at: "2026-12-10T12:00:00+00:00", source: "biqu-td1s", sample_count: 3,
      palette_values: { hex: "#FFFFFF", lab: [100, 0, 0], lab_provenance: "derived", td_mm: i === 0 ? 5.7 : 2.9 },
    }));
    entries[26] = { ...entries[26], label: "Nix sample", sample_type: "printed_sample",
      source: "nix-mini3-usb-experimental", palette_values: { hex: "#008855",
        lab: [48.123, -38.456, 20.789], lab_provenance: "measured", td_mm: null } };
    entries[1].label = "<img src=x onerror=alert(1)>";
    let releaseSlow;
    let requestCount = 0;
    await page.route("**/api/saved-measurements?*", async (route) => {
      requestCount++;
      const params = new URL(route.request().url()).searchParams;
      const query = params.get("q");
      if (query === "error") return route.fulfill({ status: 503, json: { detail: "Saved measurements are unavailable" } });
      if (query === "slow") await new Promise((resolve) => { releaseSlow = resolve; });
      const selected = query ? entries.filter((e) => e.label.includes(query)) : entries;
      const offset = Number(params.get("offset"));
      await route.fulfill({ json: { entries: selected.slice(offset, offset + 25), total: selected.length, offset, limit: 25 } });
    });
    const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:18004";
    await page.goto(url);
    await page.locator("#recipes tr").first().waitFor();
    const slot = page.getByRole("button", { name: /^Edit slot 1,/ });
    await slot.click();
    const originalSlot = await slot.textContent();
    await page.evaluate(() => fillEditor({ name: "Unrelated spool", manufacturer: "Previous brand", material: "PETG", hex: "#123456", inventory: { spool_id: 9, spool_scope_id: "spoolman:fixture:9" } }));
    await page.locator("#choose-saved-measurement").click();
    await page.getByText("Showing 25 of 27 saved readings.", { exact: true }).waitFor();
    assert.equal(await page.locator("#saved-measurements-results img").count(), 0);
    await page.locator("#saved-measurements-more").click();
    await page.getByText("Showing 27 of 27 saved readings.", { exact: true }).waitFor();
    assert.equal(await page.locator("#saved-measurements-results .catalogue-option").nth(25).evaluate(e => e === document.activeElement), true);
    // A first-page row must remain selectable after another page is appended.
    await page.locator("#saved-measurements-results .catalogue-option").first().click();
    assert.equal(await page.locator("#saved-measurements-dialog").isVisible(), false);
    assert.equal(await page.locator("#filament-name").inputValue(), "Saved spool 0");
    assert.equal(await page.locator("#filament-material").inputValue(), "");
    assert.equal(await page.locator("#filament-brand").inputValue(), "");
    assert.equal(await page.locator("#filament-td").inputValue(), "5.7");
    assert.equal(await page.locator("#filament-hex").inputValue(), "#FFFFFF");
    assert.equal(await page.evaluate(() => editorColor.inventory), undefined);
    assert.equal(await page.evaluate(() => editorColor.scannerSpoolLabel), "Saved spool 0");
    assert.match(await page.locator("#editor-color-source").textContent(), /Lab derived from hex/);
    assert.equal(await slot.textContent(), originalSlot);
    await page.locator("#apply-filament").click();
    assert.equal(await page.locator("#edit-dialog").isVisible(), true);
    await page.locator("#filament-material").fill("PLA");
    await page.locator("#filament-brand").fill("Fixture brand");
    const [solved] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/api/solve")),
      page.locator("#apply-filament").click(),
    ]);
    assert.equal(solved.status(), 200, await solved.text());
    const loaded = solved.request().postDataJSON().filaments[0];
    assert.equal(loaded.name, "Saved spool 0");
    assert.equal(loaded.td_mm, 5.7);
    assert.equal(loaded.lab_provenance, "derived");
    assert.equal(loaded.material, "PLA");
    await slot.click();
    const beforeNix = await slot.textContent();
    const chooseNix = async () => {
      await page.locator("#choose-saved-measurement").click();
      await page.locator("#saved-measurements-search").fill("Nix sample");
      await page.getByText("Showing 1 of 1 saved readings.", { exact: true }).waitFor();
      await page.locator("#saved-measurements-results .catalogue-option").click();
    };
    await chooseNix();
    assert.equal(await page.locator("#filament-hex").inputValue(), "#008855");
    assert.equal(await page.locator("#filament-td").inputValue(), "");
    assert.equal(await page.locator("#filament-material").inputValue(), "");
    assert.equal(await page.locator("#filament-brand").inputValue(), "");
    assert.equal(await page.evaluate(() => editorColor.scannerSpoolLabel), "Nix sample");
    assert.deepEqual(await page.locator("#lab-l, #lab-a, #lab-b").evaluateAll(nodes => nodes.map(n => Number(n.value))), [48.123, -38.456, 20.789]);
    assert.equal(await slot.textContent(), beforeNix);
    assert.equal(await page.locator("#filament-name").inputValue(), "Nix sample");
    await page.locator("#filament-material").fill("PLA");
    const nixSolve = page.waitForRequest(r => r.url().endsWith("/api/solve"));
    await page.locator("#apply-filament").click();
    const nixFilament = (await nixSolve).postDataJSON().filaments[0];
    assert.equal(nixFilament.hex, "#008855");
    assert.equal(nixFilament.td_mm, null);
    assert.equal(nixFilament.material, "PLA");
    assert.equal(nixFilament.manufacturer, "Unspecified");
    assert.equal(nixFilament.lab_provenance, "measured");
    assert.notEqual(await slot.textContent(), beforeNix);
    await page.getByRole("button", { name: /^Edit slot 2,/ }).click();
    assert.equal(await page.evaluate(() => editorColor.scannerSpoolLabel), undefined);
    await chooseNix();
    assert.equal(await page.evaluate(() => editorColor.scannerSpoolLabel), "Nix sample");
    await page.locator("#close-dialog").click();
    await slot.click();
    assert.equal(await page.evaluate(() => editorColor.scannerSpoolLabel), "Nix sample");
    await page.locator("#choose-saved-measurement").click();
    await page.getByText("Showing 25 of 27 saved readings.", { exact: true }).waitFor();
    const search = page.locator("#saved-measurements-search");
    await search.fill("missing");
    await page.getByText(/No matching saved readings/).waitFor();
    await search.fill("error");
    await page.getByText("Saved measurements are unavailable", { exact: true }).waitFor();
    await search.fill("slow");
    await page.waitForRequest((r) => r.url().includes("q=slow"));
    await page.locator("#saved-measurements-close").click();
    await page.locator("#choose-saved-measurement").click();
    await page.getByText("Showing 25 of 27 saved readings.", { exact: true }).waitFor();
    releaseSlow();
    await page.waitForResponse((r) => r.url().includes("q=slow"));
    assert.equal(await page.locator("#saved-measurements-results .catalogue-option").count(), 25);
    assert.equal(await page.locator("#saved-measurements-dialog").evaluate((el) => el.scrollWidth <= el.clientWidth), true);
    await page.locator("#saved-measurements-close").click();
    await page.locator("#close-dialog").click();
    await page.route("**/api/config", async (route) => {
      const response = await route.fetch();
      const config = await response.json();
      await route.fulfill({ json: { ...config, saved_measurements_available: false } });
    });
    const before = requestCount;
    await page.reload();
    await page.locator("#recipes tr").first().waitFor();
    await slot.click();
    assert.equal(await page.locator("#choose-saved-measurement").isVisible(), false);
    assert.equal(requestCount, before);
    assert.deepEqual(errors, []);
    console.log("Saved-measurement picker passed: pagination, escaped labels, provenance, required material, explicit apply, stale response, error and empty states, mobile layout, private availability.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
