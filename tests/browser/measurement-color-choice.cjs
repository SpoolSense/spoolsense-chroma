// Run against a temporary CHROMA_DB with CHROMA_SCANNER_SIMULATED=1.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const hex = "#4090AE";
const lab = [55, -35, -12];
const label = "measurement choice fixture";

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/api/filaments?*", (route) => route.fulfill({ json: {
      total: 2,
      entries: [
        { name: "Fixture teal", manufacturer: "Fixture brand", material: "PETG", hex, lab, lab_provenance: "measured", td_mm: 6.4, origin: "manual" },
        { name: "Fixture white", manufacturer: "Fixture brand", material: "PLA", hex: "#F0F0F0", origin: "manual" },
      ],
    } }));
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: "simulated-td1s" } }));
    await page.goto(url);
    await page.locator("#recipes tr").first().waitFor();

    const slot = page.getByRole("button", { name: /^Edit slot 1,/ });
    const color = page.getByLabel("Hex color");
    const td = page.getByLabel("Transmission distance (TD) in mm (optional)");
    const colorSource = page.locator("#editor-color-source");
    const tdSource = page.locator("#editor-td-source");
    const values = page.getByLabel("Use from this measurement");
    const use = page.getByRole("button", { name: "Use filament" });

    async function apply(expected) {
      const [solve] = await Promise.all([
        page.waitForResponse((response) => response.url().endsWith("/api/solve")),
        use.click(),
      ]);
      assert.equal(solve.status(), 200, solve.ok() ? undefined : await solve.text());
      assert.deepEqual(solve.request().postDataJSON().filaments[0], expected);
    }

    async function openScanner() {
      await page.getByRole("button", { name: "Measure filament" }).click();
      return page.getByLabel("Local spool label");
    }

    async function capture() {
      await page.getByRole("button", { name: "Start capture" }).click();
      await values.waitFor();
      assert.equal(await values.inputValue(), "color-and-td");
      assert.match(await page.locator("#scanner-review-help").textContent(), /full reading.*local measurement ledger.*Use filament/);
    }

    async function approve(name) {
      const [saved] = await Promise.all([
        page.waitForResponse((response) => /\/api\/scanner\/captures\/[^/]+\/save$/.test(response.url())),
        page.getByRole("button", { name }).click(),
      ]);
      assert.equal(saved.status(), 200, saved.ok() ? undefined : await saved.text());
      await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
      const { measurement, palette_values: captured } = await saved.json();
      assert.equal(measurement.scope_id, `simulated:local:${label}`);
      assert.equal(measurement.hex, captured.hex);
      assert.equal(measurement.td_mm, captured.td_mm);
      assert.equal(measurement.source, "simulated-td1s");
      return captured;
    }

    await slot.click();
    await page.locator("#catalogue-picker summary").click();
    await page.getByRole("button", { name: /Fixture teal/ }).click();
    await page.getByLabel("Name", { exact: true }).fill("Edited fixture teal");
    assert.equal(await td.inputValue(), "6.4");
    await (await openScanner()).fill(label);
    await capture();
    await values.selectOption("td-only");
    const measured = await approve("Save measurement and use TD");
    assert.notEqual(measured.hex, hex);
    assert.equal(await color.inputValue(), hex);
    assert.equal(await td.inputValue(), String(measured.td_mm));
    assert.match(await colorSource.textContent(), /^Local catalogue.*measured CIELAB/);
    assert.match(await tdSource.textContent(), /Simulated TD1S measurement/);
    assert.match(await slot.textContent(), /Cyan.*Synthetic example/);
    const original = { name: "Edited fixture teal", manufacturer: "Fixture brand", material: "PETG", hex, lab, lab_provenance: "measured", td_mm: measured.td_mm, simulated: true };
    await apply(original);
    assert.match(await slot.textContent(), /Measured CIELAB.*Local catalogue.*TD .*Simulated TD1S measurement/);

    await slot.click();
    await page.getByLabel("a*", { exact: true }).fill("-20");
    assert.equal(await td.inputValue(), String(measured.td_mm));
    assert.match(await colorSource.textContent(), /^Custom color/);
    await color.fill("#A5AB12");
    assert.equal(await td.inputValue(), String(measured.td_mm));
    assert.match(await tdSource.textContent(), /Simulated TD1S measurement/);
    const custom = { ...original, hex: "#A5AB12", lab: null, lab_provenance: null };
    await apply(custom);

    await slot.click();
    assert.equal(await (await openScanner()).inputValue(), label);
    await page.getByRole("button", { name: "Close measurement" }).click();
    await td.fill("-1");
    assert.equal(await td.evaluate((input) => input.validity.rangeUnderflow), true);
    await td.fill("0");
    assert.match(await tdSource.textContent(), /TD 0 mm \(Manual entry\)/);
    await apply({ ...custom, td_mm: 0 });

    await slot.click();
    assert.equal(await td.inputValue(), "0");
    await td.fill("");
    await apply({ ...custom, td_mm: null });

    await slot.click();
    await td.fill("9");
    await page.locator("#catalogue-picker summary").click();
    await page.getByRole("button", { name: /Fixture white/ }).click();
    assert.equal(await td.inputValue(), "");
    await (await openScanner()).fill(label);
    await capture();
    const full = await approve("Save measurement and use color");
    assert.equal(await color.inputValue(), full.hex);
    assert.equal(await td.inputValue(), String(full.td_mm));
    assert.match(await colorSource.textContent(), /^Simulated TD1S measurement.*Lab derived from hex/);
    await apply({ name: "Fixture white", manufacturer: "Fixture brand", material: "PLA", ...full, simulated: true });
    const editorSpool = { spool_id: 7, spool_scope_id: "fixture-a:7", name: "Fixture spool", material: "PETG" };
    let capturedSpool;
    let inlineSaves = 0;
    await page.route("**/api/scanner/captures", (route) => route.fulfill({ json: {
      id: "fixture", token: "fixture", state: "complete", simulated: true, inventory_spool: capturedSpool,
      scope_id: capturedSpool.spool_scope_id, result: { ...full, sample_count: 8, stability: "stable" },
    } }));
    await page.route("**/api/scanner/captures/fixture/save", (route) => {
      inlineSaves++;
      return route.fulfill({ json: { measurement: { id: 1 }, palette_values: full } });
    });
    await slot.click();
    await page.evaluate(({ inventory, hex, lab }) => fillEditor({ ...inventory, inventory, hex, lab, lab_provenance: "measured" }), { inventory: editorSpool, hex, lab });
    for (const [id, scope] of [[8, "fixture-a:8"], [7, "fixture-b:7"], [7, "fixture-a:7"]]) {
      capturedSpool = { ...editorSpool, spool_id: id, spool_scope_id: scope };
      await openScanner();
      await page.locator("#scanner-inline").check();
      await capture();
      const matches = scope === editorSpool.spool_scope_id;
      assert.equal(await values.locator('option[value="td-only"]').evaluate((option) => option.disabled), !matches);
      if (!matches) {
        assert.match(await page.locator("#scanner-review-help").textContent(), /select the same Spoolman spool/);
        // Force the disabled choice through the DOM to exercise the save handler's guard.
        await values.evaluate((select) => { select.value = "td-only"; });
        await page.locator("#scanner-save").click();
        assert.equal(await values.inputValue(), "color-and-td");
        assert.equal(inlineSaves, 0);
        await page.getByRole("button", { name: "Close measurement" }).click();
      } else {
        await values.selectOption("td-only");
        await page.locator("#scanner-save").click();
        await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
        assert.equal(inlineSaves, 1);
        assert.equal(await color.inputValue(), hex);
        assert.equal(await td.inputValue(), String(full.td_mm));
      }
    }
    assert.deepEqual(errors, []);
    console.log("Measurement color choice browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
