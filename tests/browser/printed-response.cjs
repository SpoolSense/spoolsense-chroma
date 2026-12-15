// Run against a temporary database. No physical scanner is used.
const assert = require("node:assert/strict");
const path = require("node:path");
const { tmpdir } = require("node:os");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:18002");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#advanced-toggle").click();
    const filaments = await page.evaluate(() => solveFilaments());
    const original = structuredClone(filaments);
    const profile = {
      schema_version: 1, model: "spool-response-n3-v1", provenance: "camera-estimate",
      name: "Browser response fixture", evidence: "Synthetic interface fixture, not print measurements",
      context: { printer: "Example printer", process: "Example process", nozzle_mm: 0.4, layer_height_mm: 0.2,
        slicer: "bambu", spool_ids: filaments.map((_, i) => `fixture-${i + 1}`) },
      filaments, response: filaments.map((f, i) => ({ hex: f.hex, optical_factor: i === 4 ? 0.25 : 1 })),
    };
    async function load(value) {
      const checked = page.waitForResponse((r) => r.url().endsWith("/api/response-profile/inspect"));
      await page.locator("#response-profile-file").setInputFiles({ name: "profile.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(value)) });
      const response = await checked;
      assert.equal(response.status(), 200, await response.text());
      // Inspection may finish after the user closes the dialog.
      await page.getByText("Profile checked. It is not active yet.").waitFor({ state: "attached" });
    }
    async function solveAction(action) {
      const [response] = await Promise.all([page.waitForResponse((r) => r.url().endsWith("/api/solve")), action()]);
      assert.equal(response.status(), 200, await response.text());
      await page.locator("#recipes tr").first().waitFor();
      return response.json();
    }
    await page.locator("#response-profile-open").click();
    await load(profile);
    assert.equal(await page.locator("#prediction-mode").inputValue(), "automatic");
    assert.equal(await page.locator("#response-profile-activate").isDisabled(), true);
    await page.locator("#response-profile-confirm").check();
    let result = await solveAction(() => page.locator("#response-profile-activate").click());
    assert.equal(result.mix_model, "spool-response-n3-v1");
    assert.deepEqual(result.prediction, { mode: "spool-response" });
    assert(result.recipes.every((r) => r.prediction_source === "spool-response"));
    assert.deepEqual(await page.evaluate(() => solveFilaments()), original);
    await page.locator("#response-profile-close").click();
    assert.equal(await page.locator("#palette-advisor").isDisabled(), true);
    assert.match(await page.locator("#recipes").textContent(), /Same recipe, raw palette/);
    const [download] = await Promise.all([page.waitForEvent("download"), page.locator("#download").click()]);
    const json = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.deepEqual(json.response_profile.response, profile.response);
    assert.deepEqual(json.print_context, profile.context);
    const raw = json.filaments.map(({ hex, td_mm }) => ({ hex, td_mm: td_mm ?? null }));
    assert.deepEqual(raw, original.map(({ hex, td_mm }) => ({ hex, td_mm })));

    await page.locator("#response-profile-open").click();
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await page.locator("#response-profile-confirm").isVisible());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({ path: path.join(process.env.CHROMA_BROWSER_ARTIFACTS || tmpdir(), "chroma-printed-response-mobile.png"), fullPage: true });
    await page.locator("#response-profile-close").click();
    result = await solveAction(() => page.locator("#prediction-mode").selectOption("color-only"));
    assert.equal(result.response_profile, undefined);
    assert.equal(await page.locator("#response-mode-option").evaluate((option) => option.disabled), true);

    // Loading a profile with different readings must not silently replace the palette.
    const changed = structuredClone(profile);
    changed.filaments[0].hex = "#123456";
    await page.locator("#response-profile-open").click();
    await load(changed);
    assert.equal(await page.locator("#response-profile-confirm").isDisabled(), true);
    assert.deepEqual(await page.evaluate(() => solveFilaments()), original);
    await solveAction(() => page.locator("#response-profile-palette").click());
    assert.equal((await page.evaluate(() => solveFilaments()))[0].hex, "#123456");
    await page.locator("#response-profile-confirm").check();
    await solveAction(() => page.locator("#response-profile-activate").click());
    await page.locator("#response-profile-close").click();
    await solveAction(() => page.locator("#conversion-slicer").selectOption("orca"));
    assert.equal(await page.locator("#prediction-mode").inputValue(), "color-only");
    assert.equal(await page.locator("#response-profile-active").isVisible(), false);

    // A palette edit invalidates an active response profile.
    await page.locator("#response-profile-open").click();
    await page.locator("#response-profile-confirm").check();
    await solveAction(() => page.locator("#response-profile-activate").click());
    await page.locator("#response-profile-close").click();
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.locator("#filament-td").fill("4.2");
    result = await solveAction(() => page.getByRole("button", { name: "Use filament" }).click());
    assert.equal(result.prediction.mode, "color-only");
    assert.equal(result.response_profile, undefined);
    // A pending inspection cannot expose an unconfirmed prediction mode.
    await page.locator("#response-profile-open").click();
    let releaseInspect;
    let inspectStarted;
    const inspectGate = new Promise((resolve) => { releaseInspect = resolve; });
    const inspecting = new Promise((resolve) => { inspectStarted = resolve; });
    await page.route("**/api/response-profile/inspect", async (route) => {
      inspectStarted();
      await inspectGate;
      await route.continue();
    });
    const loading = load(changed);
    await inspecting;
    await page.locator("#response-profile-close").click();
    assert.equal(await page.locator("#response-mode-option").evaluate((option) => option.disabled), true);
    releaseInspect();
    await loading;
    await page.unroute("**/api/response-profile/inspect");
    await page.locator("#response-profile-open").click();
    await solveAction(() => page.locator("#response-profile-palette").click());
    await page.locator("#response-profile-confirm").check();

    // An activation that finishes after a new solve must not replace its mode or profile.
    async function raceActivation(changeSetting, expectedMode) {
      let releaseActivation;
      let activationStarted;
      const activationGate = new Promise((resolve) => { releaseActivation = resolve; });
      const activating = new Promise((resolve) => { activationStarted = resolve; });
      await page.route("**/api/solve", async (route) => {
        if (route.request().postDataJSON().prediction.mode === "spool-response") {
          activationStarted();
          await activationGate;
        }
        await route.continue();
      });
      await page.locator("#response-profile-activate").click();
      await activating;
      await page.locator("#response-profile-close").click();
      assert.equal(await page.locator("#prediction-mode").inputValue(), "color-only");
      await solveAction(changeSetting);
      releaseActivation();
      await page.waitForFunction(() => !responseProfileBusy);
      assert.equal(await page.locator("#prediction-mode").inputValue(), expectedMode);
      assert.equal(await page.evaluate(() => Boolean(activeResponseProfile)), false);
      assert((await page.locator("#recipes tr").count()) > 0);
      await page.unroute("**/api/solve");
    }
    await raceActivation(() => page.locator("#prediction-mode").selectOption("td-experimental"), "td-experimental");
    await solveAction(() => page.locator("#prediction-mode").selectOption("color-only"));
    await page.locator("#response-profile-open").click();
    await page.locator("#response-profile-confirm").check();
    await raceActivation(() => page.locator("#conversion-slicer").selectOption("orca"), "color-only");
    assert.equal(await page.locator("#conversion-slicer").inputValue(), "orca");

    // A failed activation keeps the previously usable recipe plan.
    await page.locator("#response-profile-open").click();
    await page.locator("#response-profile-confirm").check();
    await page.route("**/api/solve", (route) => route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Fixture activation failure" }) }));
    await page.locator("#response-profile-activate").click();
    await page.getByText("Fixture activation failure", { exact: true }).waitFor();
    assert.equal(await page.locator("#prediction-mode").inputValue(), "color-only");
    assert.equal(await page.evaluate(() => Boolean(activeResponseProfile)), false);
    assert((await page.locator("#recipes tr").count()) > 0);
    await page.unroute("**/api/solve");

    // Switching from an invalid TD experiment to printed response hides its error.
    await page.locator("#response-profile-close").click();
    await solveAction(() => page.locator("#prediction-mode").selectOption("td-experimental"));
    await page.locator("#td-path").fill("0");
    await page.locator("#td-path").blur();
    const predictionError = page.locator("#prediction-settings-error");
    await predictionError.waitFor({ state: "visible" });
    await page.locator("#response-profile-open").click();
    await page.locator("#response-profile-confirm").check();
    await solveAction(() => page.locator("#response-profile-activate").click());
    await page.locator("#response-profile-close").click();
    assert.equal(await page.locator("#prediction-mode").inputValue(), "spool-response");
    assert.equal(await predictionError.isVisible(), false);
    assert.deepEqual(errors, []);
    console.log("Printed response browser checks passed: explicit activation, raw data, export, mobile, palette and slicer invalidation.");
  } finally { await browser.close(); }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
