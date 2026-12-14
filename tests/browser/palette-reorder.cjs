// Run against the isolated browser fixture server; no hardware is used.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { tmpdir } = require("node:os");
const { chromium } = require("playwright");

function solveResponse(page) {
  return page.waitForResponse(response => response.url().endsWith("/api/solve"));
}

async function settled(page, action) {
  const [response] = await Promise.all([solveResponse(page), action()]);
  assert.equal(response.status(), 200, await response.text());
  await page.locator("#recipes tr").first().waitFor();
  return response.request().postDataJSON();
}

async function drag(page, from, to, selector = ".slot-grip") {
  await page.locator("#palette-slots").scrollIntoViewIfNeeded();
  const grips = page.locator(selector);
  const source = await grips.nth(from).boundingBox();
  const target = await grips.nth(to).boundingBox();
  await page.mouse.move(source.x + source.width / 2, source.y + source.height / 2);
  await page.mouse.down();
  await page.mouse.move(target.x + target.width / 2, target.y + target.height / 2, { steps: 10 });
  await page.mouse.up();
}

async function main() {
  const url = process.env.CHROMA_BROWSER_URL;
  assert.ok(url, "Run with the isolated browser runner: CHROMA_BROWSER_URL is required");
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 1400 }, hasTouch: true });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url);
    await page.locator("#recipes tr").first().waitFor();
    await settled(page, () => page.evaluate(() => {
      const measured = { ...palette[0], synthetic: false, source: "Measured fixture",
        lab: [60, -30, -10], lab_provenance: "measured", td_mm: 2.5,
        scannerSpoolLabel: "fixture-cyan", inventory: { spool_id: 7, spool_scope_id: "fixture:7" },
        printer_slot: { slot_id: "fixture-slot" }, scannerInput: { hex: palette[0].hex, td_mm: 2.5 } };
      updatePalette([measured, ...palette.slice(1),
        { name: "Red fixture", hex: "#C83229", material: "PLA", optional: "extra" },
        { name: "Blue fixture", hex: "#264A9B", material: "PLA", optional: "extra" }]);
    }));
    const original = await page.evaluate(() => structuredClone(palette));
    assert.equal(original.length, 7);
    await page.locator("#advanced-toggle").click();
    const targetHex = await page.locator("#recipes tr th .hex").first().textContent();
    await page.getByRole("button", { name: `Edit recipe for ${targetHex}`, exact: true }).click();
    await page.locator("#recipe-slot-1").selectOption("0");
    await page.locator("#recipe-share-1").fill("40");
    await page.locator("#recipe-slot-2").selectOption("2");
    await page.locator("#recipe-share-2").fill("60");
    await page.locator("#recipe-slot-3").selectOption("");
    await settled(page, () => page.getByRole("button", { name: "Apply recipe", exact: true }).click());

    const moved = await settled(page, () => drag(page, 0, 6));
    const expected = [...original.slice(1), original[0]].map((filament, index) => ({ ...filament, slot: index + 1 }));
    assert.deepEqual(await page.evaluate(() => structuredClone(palette)), expected);
    assert.deepEqual(moved.overrides[targetHex], { indices: [6, 1], ratios: [0.4, 0.6] });
    assert.equal(await page.locator("#edit-dialog").isVisible(), false);
    assert.match(await page.locator("#palette-reorder-status").textContent(), /moved to slot 7/);
    assert.equal(await page.locator(".slot-grip").nth(6).evaluate(node => node === document.activeElement), true);
    assert.deepEqual(await page.locator(".slot-number").allTextContents(), ["01", "02", "03", "04", "05", "06", "07"]);

    // Keyboard movement carries the same measurements and manual ingredients back.
    const restored = await settled(page, () => page.locator(".slot-grip").nth(6).press("Home"));
    assert.deepEqual(await page.evaluate(() => structuredClone(palette)), original);
    assert.deepEqual(restored.overrides[targetHex], { indices: [0, 2], ratios: [0.4, 0.6] });
    await settled(page, () => page.locator(".slot-grip").first().press("ArrowDown"));
    await settled(page, () => page.locator(".slot-grip").nth(1).press("ArrowUp"));

    // Keyboard destinations remain visible even when the palette exceeds the viewport.
    await page.setViewportSize({ width: 1280, height: 400 });
    for (const [key, destination] of [["End", 6], ["Home", 0]]) {
      await settled(page, () => page.keyboard.press(key));
      const grip = page.locator(".slot-grip").nth(destination);
      assert.equal(await grip.evaluate(node => node === document.activeElement), true);
      assert.equal(await grip.evaluate(node => {
        const rect = node.getBoundingClientRect();
        // Browser scrolling rounds fractional CSS pixels.
        return rect.top >= -1 && rect.bottom <= window.innerHeight + 1;
      }), true, `${key} reveals the destination grip`);
    }
    await page.setViewportSize({ width: 1280, height: 1400 });

    // A slow solve from an earlier order cannot overwrite a newer reorder.
    let release;
    let arrived;
    const held = new Promise(resolve => { release = resolve; });
    const started = new Promise(resolve => { arrived = resolve; });
    let hold = true;
    await page.route("**/api/solve", async route => {
      if (hold) { hold = false; arrived(); await held; }
      await route.continue();
    });
    await page.locator(".slot-grip").first().press("ArrowDown");
    await started;
    await settled(page, () => page.locator(".slot-grip").nth(1).press("ArrowUp"));
    const currentSolution = await page.evaluate(() => structuredClone(solution));
    const lateResponse = solveResponse(page);
    release();
    await (await lateResponse).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.deepEqual(await page.evaluate(() => structuredClone(solution)), currentSolution);
    await page.unroute("**/api/solve");
    const [manualFile] = await Promise.all([page.waitForEvent("download"), page.locator("#download").click()]);
    const manualPlan = JSON.parse(await fs.readFile(await manualFile.path(), "utf8"));
    assert.deepEqual(manualPlan.recipes[0].mix, [{ slot: 1, ratio: 0.4 }, { slot: 3, ratio: 0.6 }]);

    // Dropping outside the palette and pressing Escape do not reorder or open the editor.
    for (const cancel of ["outside", "escape"]) {
      await page.locator("#palette-slots").scrollIntoViewIfNeeded();
      const grip = await page.locator(".slot").first().boundingBox();
      await page.mouse.move(grip.x + 10, grip.y + 10);
      await page.mouse.down();
      await page.mouse.move(grip.x + 50, grip.y + 80, { steps: 5 });
      assert.equal(await page.locator(".slot-dragging").count(), 1);
      if (cancel === "escape") {
        await page.mouse.move(grip.x + 10, grip.y + 10);
        await page.keyboard.press("Escape");
      }
      else await page.mouse.move(10, 100);
      await page.mouse.up();
      assert.deepEqual(await page.evaluate(() => structuredClone(palette)), original);
      assert.equal(await page.locator("#edit-dialog").isVisible(), false);
      assert.equal(await page.locator(".slot-dragging, .slot-drop-target").count(), 0);
    }
    // An ordinary click still edits the filament.
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.locator("#edit-dialog").waitFor({ state: "visible" });
    assert.equal(await page.locator("#filament-name").inputValue(), original[0].name);
    await page.locator("#close-dialog").click();

    // An active order-specific profile must not follow the old slot numbers.
    const filaments = await page.evaluate(() => solveFilaments());
    const profile = { schema_version: 1, model: "spool-response-n3-v1", provenance: "camera-estimate",
      name: "Reorder fixture", evidence: "Synthetic browser fixture",
      context: { printer: "Fixture printer", process: "Fixture process", nozzle_mm: 0.4,
        layer_height_mm: 0.2, slicer: await page.locator("#conversion-slicer").inputValue(),
        spool_ids: filaments.map((_, i) => `fixture-${i}`) },
      filaments, response: filaments.map(f => ({ hex: f.hex, optical_factor: 1 })) };
    await page.locator("#response-profile-open").click();
    await page.locator("#response-profile-file").setInputFiles({ name: "profile.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(profile)) });
    await page.getByText("Profile checked. It is not active yet.").waitFor();
    await page.locator("#response-profile-confirm").check();
    await settled(page, () => page.locator("#response-profile-activate").click());
    await page.locator("#response-profile-close").click();
    const afterProfile = await settled(page, () => drag(page, 6, 0, ".slot"));
    assert.equal(afterProfile.response_profile, undefined);
    assert.equal(afterProfile.calibration, undefined);
    assert.match(await page.locator("#status").textContent(), /calibration cleared/);
    assert.equal(await page.locator("#prediction-mode").inputValue(), "color-only");

    // Real touch input uses the grip in the mobile two-column layout.
    await page.setViewportSize({ width: 390, height: 900 });
    await page.locator("#palette-slots").scrollIntoViewIfNeeded();
    const beforeTouch = await page.evaluate(() => palette.map(f => f.name));
    const first = await page.locator(".slot-grip").first().boundingBox();
    const fourth = await page.locator(".slot-grip").nth(3).boundingBox();
    const cdp = await page.context().newCDPSession(page);
    const touch = async (type, box) => cdp.send("Input.dispatchTouchEvent", { type,
      touchPoints: box ? [{ x: box.x + box.width / 2, y: box.y + box.height / 2 }] : [] });
    const touchSolve = solveResponse(page);
    await touch("touchStart", first);
    await touch("touchMove", { ...first, y: first.y + 10 });
    await touch("touchMove", fourth);
    await touch("touchEnd");
    assert.equal((await touchSolve).status(), 200);
    await page.locator("#recipes tr").first().waitFor();
    const expectedTouch = [...beforeTouch];
    expectedTouch.splice(3, 0, expectedTouch.shift());
    assert.deepEqual(await page.evaluate(() => palette.map(f => f.name)), expectedTouch);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.locator(".palette").screenshot({ path: path.join(process.env.CHROMA_BROWSER_ARTIFACTS || tmpdir(), "palette-reorder-mobile.png") });

    // The sample export uses the visible order and the current manual mapping.
    await page.locator("#conversion-slicer").selectOption("orca");
    const [sample, download] = await Promise.all([
      page.waitForResponse(response => response.url().endsWith("/api/swatches")),
      page.waitForEvent("download"), page.locator("#download-swatches").click(),
    ]);
    assert.equal(sample.status(), 200, await sample.text());
    assert.deepEqual(sample.request().postDataJSON().filaments.map(f => f.name), expectedTouch);
    assert.equal(await download.failure(), null);
    const [planFile] = await Promise.all([page.waitForEvent("download"), page.locator("#download").click()]);
    const plan = JSON.parse(await fs.readFile(await planFile.path(), "utf8"));
    assert.deepEqual(plan.filaments.map(f => f.name), expectedTouch);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exit(1); });
