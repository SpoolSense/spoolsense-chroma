// Start a local Chroma server and install Playwright.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";

function responseFor(page, endpoint) {
  return page.waitForResponse((response) => response.url().endsWith(`/api/${endpoint}`));
}

function jsonFile(name, content) {
  return { name, mimeType: "application/json", buffer: Buffer.from(JSON.stringify(content)) };
}

async function setPureRecipe(page, hex, index) {
  await page.getByRole("button", { name: `Edit recipe for ${hex}` }).click();
  const dialog = page.getByRole("dialog", { name: "Edit recipe" });
  await dialog.getByLabel("Filament 1").selectOption(String(index));
  await dialog.getByLabel("Filament 2").selectOption("");
  await dialog.getByLabel("Filament 3").selectOption("");
  await dialog.getByLabel("Share 1 (%)").fill("100");
  await dialog.getByRole("button", { name: "Apply recipe" }).click();
  await dialog.waitFor({ state: "hidden" });
}

async function enterLab(reading, values) {
  for (const [index, label] of ["L*", "a*", "b*"].entries()) {
    await reading.getByLabel(label, { exact: true }).fill(String(values[index]));
  }
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() => {
      const send = window.fetch.bind(window);
      window.fetch = (path, options) => {
        if (path === "/api/convert") window.conversionSettings = options.body.get("settings");
        if (path === "/api/solve" && window.blockSolve) {
          window.unexpectedSolve = true;
          return Promise.resolve(new Response(JSON.stringify({ detail: "Server is busy." }), { status: 503 }));
        }
        return send(path, options);
      };
    });
    const [initial] = await Promise.all([responseFor(page, "solve"), page.goto(url)]);
    assert.equal(initial.status(), 200);
    await page.locator("#advanced-toggle").click();
    const { targets, filaments } = initial.request().postDataJSON();
    const slicer = page.locator("#conversion-slicer");
    const readyRecipes = page.locator("#recipes tr");
    await readyRecipes.first().waitFor();
    await page.evaluate(() => { window.blockSolve = true; });
    await slicer.selectOption(await slicer.inputValue() === "bambu" ? "orca" : "bambu");
    assert.equal(await page.evaluate(() => window.unexpectedSolve), undefined);
    assert.equal(await readyRecipes.count(), targets.length);
    assert.equal(await page.getByRole("button", { name: "Download converted 3MF" }).isEnabled(), true);
    await page.evaluate(() => { window.blockSolve = false; });
    const [first, second] = targets;
    await setPureRecipe(page, first, 0);
    await setPureRecipe(page, second, 1);

    // Lab values and print runs below are synthetic fixtures.
    const fixtureKey = {
      slicer: "orca",
      filaments: filaments.map((filament, index) => ({ slot: index + 1, ...filament })),
      tiles: [
        { number: 1, target_hex: first, physical_slots: [1], ratios: [1] },
        { number: 2, target_hex: second, physical_slots: [2], ratios: [1] },
      ],
    };
    const toolbar = page.getByRole("button", { name: "Print calibration", exact: true });
    const dialog = page.getByRole("dialog", { name: "Print calibration" });
    const close = dialog.getByRole("button", { name: "Close print calibration" });
    const keyFile = dialog.getByLabel("Import swatch color key");
    const profileFile = dialog.getByLabel("Load calibration profile");
    const activate = dialog.getByRole("button", { name: "Activate profile" });
    const confirm = dialog.getByRole("checkbox", { name: "I am using the same physical spools and print settings" });
    const active = page.locator("#print-calibration-active");
    await toolbar.click();
    await keyFile.setInputFiles({ name: "oversize.json", mimeType: "application/json", buffer: Buffer.alloc(256 * 1024 + 1) });
    await dialog.getByText("Choose a JSON file no larger than 256 KiB.").waitFor();
    await keyFile.setInputFiles(jsonFile("color-key.json", fixtureKey));
    await dialog.getByText("2 swatch tiles loaded.").waitFor();
    await dialog.getByLabel("Profile name").fill("Fixture measured profile");
    await dialog.getByLabel("Measurement instrument").fill("Fixture instrument");
    await dialog.getByLabel("Printer", { exact: true }).fill("Fixture printer");
    await dialog.getByLabel("Print process").fill("Fixture process");
    await dialog.getByLabel("Nozzle diameter (mm)").fill("0.4");
    await dialog.getByLabel("Layer height (mm)").fill("0.2");
    const spoolIds = filaments.map((_, index) => `fixture-spool-${index + 1}`);
    await dialog.getByLabel("Physical spool IDs, one per line in slot order").fill(spoolIds.join("\n"));
    await dialog.getByLabel("Default lookup print run").fill("fixture lookup run");
    const holdoutRun = dialog.getByLabel("Default holdout print run");
    await holdoutRun.fill("fixture lookup run");
    const firstTile = dialog.locator("details").filter({ hasText: /^Tile 1/ });
    const firstReading = firstTile.getByRole("group", { name: "Measurement 1" });
    for (const label of ["L*", "a*", "b*"]) assert.equal(await firstReading.getByLabel(label, { exact: true }).inputValue(), "");
    await enterLab(firstReading, [52, 10, 14]);
    await firstTile.getByRole("button", { name: "Add measurement" }).click();
    const paired = firstTile.getByRole("group", { name: "Measurement 2" });
    assert.equal(await paired.getByLabel("Role").inputValue(), "holdout");
    await enterLab(paired, [53, 10, 14]);
    const secondTile = dialog.locator("details").filter({ hasText: /^Tile 2/ });
    await secondTile.locator("summary").click();
    const uncovered = secondTile.getByRole("group", { name: "Measurement 1" });
    await uncovered.getByLabel("Role").selectOption("holdout");
    await uncovered.getByLabel("Print run", { exact: true }).fill("fixture additional holdout");
    await enterLab(uncovered, [60, 4, 18]);

    const build = dialog.getByRole("button", { name: "Build profile" });
    await build.click();
    await dialog.getByText("Use separate print run labels for lookup and holdout measurements.").waitFor();
    await holdoutRun.fill("fixture independent holdout");
    const [built] = await Promise.all([responseFor(page, "calibration/build"), build.click()]);
    assert.equal(built.status(), 200);
    const { profile, evaluation } = await built.json();
    assert.equal(evaluation.covered_holdout_samples, 1);
    assert.equal(evaluation.uncovered_holdout_samples, 1);
    await dialog.getByRole("heading", { name: profile.name }).waitFor();
    assert.match(await dialog.locator("#print-calibration-context").textContent(), /Fixture printer.*Fixture process.*0.4 mm nozzle.*OrcaSlicer.*Slot 1: fixture-spool-1/);
    assert.match(await dialog.locator("#print-calibration-export-context").textContent(), /Choose the recorded printer, nozzle, layer height and process in OrcaSlicer/);
    assert.equal(await dialog.getByText("1 of 2 tiles across 2 print runs").isVisible(), true);
    const medians = await dialog.locator("#print-calibration-evaluation dd").allTextContents();
    assert.deepEqual(medians.slice(1), [evaluation.paired_baseline_median_delta_e_2000, evaluation.paired_lookup_median_delta_e_2000].map((value) => value.toFixed(2)));
    assert.equal(await activate.isDisabled(), true);
    await confirm.check();
    const [calibrated] = await Promise.all([responseFor(page, "solve"), activate.click()]);
    assert.equal(calibrated.status(), 200);
    assert.deepEqual(calibrated.request().postDataJSON().calibration, profile);
    assert.deepEqual(calibrated.request().postDataJSON().print_context, profile.context);
    const solution = await calibrated.json();
    assert.equal(solution.recipes[0].calibrated, true);
    assert.equal(solution.recipes[1].calibrated, false);
    await dialog.getByText("Print calibration is active.").waitFor();
    const [profileDownload] = await Promise.all([
      page.waitForEvent("download"),
      dialog.getByRole("button", { name: "Download profile" }).click(),
    ]);
    const profilePath = await profileDownload.path();
    assert.deepEqual(JSON.parse(await readFile(profilePath, "utf8")), profile);
    await close.click();
    assert.match(await active.textContent(), /Fixture measured profile.*targets use measured recipes/);
    const rows = page.locator("#recipes tr");
    assert.equal(await rows.first().getByText("Measured recipe", { exact: true }).isVisible(), true);
    assert.equal(await rows.nth(1).getByText("Measured recipe", { exact: true }).count(), 0);
    const [recipeDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /Recipe JSON/ }).click(),
    ]);
    const plan = JSON.parse(await readFile(await recipeDownload.path(), "utf8"));
    assert.deepEqual(plan.calibration, profile);
    assert.equal(plan.recipes[0].calibrated, true);

    await rows.nth(1).getByRole("checkbox").uncheck();
    const [swatches, swatchDownload] = await Promise.all([
      responseFor(page, "swatches"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download test swatches" }).click(),
    ]);
    assert.equal(swatches.status(), 200);
    const swatchPayload = swatches.request().postDataJSON();
    assert.deepEqual(swatchPayload.calibration, profile);
    assert.deepEqual(swatchPayload.print_context, profile.context);
    assert.deepEqual(swatchPayload.overrides, { [first]: { indices: [0], ratios: [1] } });
    assert.equal(await swatchDownload.failure(), null);
    const [conversion, conversionDownload] = await Promise.all([
      responseFor(page, "convert"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(conversion.status(), 200);
    const settings = JSON.parse(await page.evaluate(() => window.conversionSettings));
    assert.deepEqual(settings.calibration, profile);
    assert.deepEqual(settings.print_context, profile.context);
    assert.equal(settings.slicer, profile.context.slicer);
    assert.equal(await conversionDownload.failure(), null);

    const [reloaded] = await Promise.all([
      responseFor(page, "solve"),
      page.getByRole("button", { name: "Load color test" }).click(),
    ]);
    assert.deepEqual(reloaded.request().postDataJSON().calibration, profile);
    await toolbar.click();
    const [cleared] = await Promise.all([
      responseFor(page, "solve"),
      dialog.getByRole("button", { name: "Clear active profile" }).click(),
    ]);
    assert.equal(cleared.request().postDataJSON().calibration, undefined);
    assert.equal(await active.isVisible(), false);
    const [inspected] = await Promise.all([
      responseFor(page, "calibration/inspect"),
      profileFile.setInputFiles(jsonFile("calibration.json", profile)),
    ]);
    assert.equal(inspected.status(), 200);
    await dialog.getByText("Profile loaded. Review the print settings before activating it.").waitFor();
    assert.equal(await confirm.isChecked(), false);
    assert.equal(await activate.isDisabled(), true);
    await confirm.check();
    let releaseActivation;
    let activationHeld;
    const held = new Promise((resolve) => { activationHeld = resolve; });
    await page.route("**/api/solve", async (route) => {
      if (!route.request().postDataJSON().calibration) return route.continue();
      const response = await route.fetch();
      await new Promise((resolve) => { releaseActivation = resolve; activationHeld(); });
      await route.fulfill({ response });
    });
    await activate.click();
    await held;
    await close.click();
    await Promise.all([
      responseFor(page, "solve"),
      page.locator("#conversion-slicer").selectOption("bambu"),
    ]);
    releaseActivation();
    await toolbar.click();
    await dialog.getByText("The workbench changed while applying this profile. Try again.").waitFor();
    assert.equal(await page.locator("#conversion-slicer").inputValue(), "bambu");
    assert.equal(await page.evaluate(() => localStorage.getItem("chroma.export-slicer")), "bambu");
    assert.equal(await active.isVisible(), false);
    await page.unroute("**/api/solve");
    await close.click();
    const [raceConversion, raceDownload] = await Promise.all([
      responseFor(page, "convert"),
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download converted 3MF" }).click(),
    ]);
    assert.equal(raceConversion.status(), 200);
    const raceSettings = JSON.parse(await page.evaluate(() => window.conversionSettings));
    assert.equal(raceSettings.slicer, "bambu");
    assert.equal(raceSettings.calibration, undefined);
    assert.equal(await raceDownload.failure(), null);
    await toolbar.click();
    await confirm.check();
    await activate.click();
    await dialog.getByText("Print calibration is active.").waitFor();
    await close.click();

    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.getByLabel("Name", { exact: true }).fill("Fixture changed filament");
    const [changed] = await Promise.all([
      responseFor(page, "solve"),
      page.getByRole("button", { name: "Use filament" }).click(),
    ]);
    assert.equal(changed.request().postDataJSON().calibration, undefined);
    assert.equal(await active.isVisible(), false);
    await toolbar.click();
    await dialog.getByText("The profile’s ordered filament palette differs from the workbench palette.").waitFor();
    assert.equal(await activate.isDisabled(), true);
    assert.equal(await confirm.isDisabled(), true);
    assert.deepEqual(errors, []);
    console.log("Print calibration browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
