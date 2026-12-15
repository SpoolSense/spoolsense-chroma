// Start a local server with CHROMA_SCANNER_SIMULATED=1 and a temporary CHROMA_DB.
// With Playwright installed, run `node tests/browser/scanner.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const device = { id: "simulated-td1s", label: "Simulated BIQU TD1S", simulated: true };

function waitForText(page, selector, text) {
  return page.waitForFunction(([selector, text]) => document.querySelector(selector)?.textContent.includes(text), [selector, text]);
}

function openSlot(page, slot) {
  return page.getByRole("button", { name: new RegExp(`^Edit slot ${slot},`) }).click();
}

async function openScanner(page, label) {
  await page.getByRole("button", { name: "Measure filament" }).click();
  await page.getByLabel("Local spool label").fill(label);
}

async function simulatedWorkflow(page) {
  const starts = [];
  const saves = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/scanner/captures")) starts.push(request);
    if (request.url().endsWith("/save") && request.url().includes("/api/scanner/")) saves.push(request);
  });
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: device.id } }));
  await page.goto(url);
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await page.getByRole("button", { name: "Hardware", exact: true }).click();
  await waitForText(page, "#hardware-status", "Simulation uses sample readings.");
  assert.equal(await page.locator("#hardware-device").inputValue(), device.id);
  await page.getByRole("button", { name: "Refresh devices" }).click();
  await waitForText(page, "#hardware-status", "Simulation uses sample readings.");
  assert.equal(starts.length, 0);
  await page.getByRole("button", { name: "Close hardware settings" }).click();
  await page.locator("#settings-close").click();

  await openSlot(page, 1);
  await page.getByLabel("Name", { exact: true }).fill("Fixture cyan");
  await page.getByLabel("Brand", { exact: true }).fill("Fixture brand");
  await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).fill("PETG");
  await page.getByLabel("Save to local catalogue").check();
  await openScanner(page, "browser test spool");
  assert.match(await page.locator("#scanner-context").textContent(), /Slot 1.*Fixture cyan.*Fixture brand.*PETG/);
  const [start] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/scanner/captures")),
    page.getByRole("button", { name: "Start capture" }).click(),
  ]);
  assert.equal(start.status(), 202);
  assert.deepEqual(start.request().postDataJSON(), { device_id: device.id, scope_id: "local:browser test spool" });
  const { id, token } = await start.json();
  const approve = page.getByRole("button", { name: "Save measurement and use color" });
  await approve.waitFor();
  assert.equal(await page.getByLabel("Local spool label").isDisabled(), true);
  assert.equal(await page.locator("#scanner-current-color").textContent(), "#009BAF");
  assert.match(await page.locator("#scanner-captured-color").textContent(), /^#[0-9A-F]{6}$/);
  assert.match(await page.locator("#scanner-td").textContent(), /^\d+(\.\d+)? mm$/);
  assert.match(await page.locator("#scanner-lab").textContent(), /^\d+\.\d+, -?\d+\.\d+, -?\d+\.\d+$/);
  assert.match(await page.locator("#scanner-source").textContent(), /Simulated TD1S/);
  assert.equal(await page.locator("#scanner-scope").textContent(), "simulated:local:browser test spool");
  assert.equal(saves.length, 0);
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#009BAF");

  let reportSaved;
  const stored = new Promise((resolve) => { reportSaved = resolve; });
  let releaseSave;
  const delivery = new Promise((resolve) => { releaseSave = resolve; });
  await page.route(`**/captures/${id}/save`, async (route) => {
    const response = await route.fetch();
    reportSaved(response.status());
    await delivery;
    await route.fulfill({ response });
  });
  await approve.click();
  assert.equal(await stored, 200);
  await waitForText(page, "#scanner-capture-status", "Saving measurement");
  assert.equal(await page.getByRole("button", { name: "Close measurement" }).isDisabled(), true);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#scanner-dialog").isVisible(), true);
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#009BAF");
  const [saved] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith(`/captures/${id}/save`)),
    Promise.resolve().then(releaseSave),
  ]);
  assert.equal(saved.status(), 200, saved.ok() ? undefined : await saved.text());
  assert.equal(saves.length, 1);
  assert.equal(saves[0].headers()["x-chroma-scanner-token"], token);
  const { measurement, palette_values: values } = await saved.json();
  assert.equal(measurement.scope_id, "simulated:local:browser test spool");
  assert.equal(measurement.source, "simulated-td1s");
  await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
  assert.equal(await page.getByLabel("Hex color").inputValue(), values.hex);
  assert.equal(await page.getByLabel("Name", { exact: true }).inputValue(), "Fixture cyan");
  assert.equal(await page.getByLabel("Brand", { exact: true }).inputValue(), "Fixture brand");
  assert.equal(await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).inputValue(), "PETG");
  assert.equal(await page.getByLabel("Save to local catalogue").isChecked(), false);
  assert.equal(await page.getByLabel("Save to local catalogue").isDisabled(), true);
  assert.match(await page.locator("#editor-color-source").textContent(), /Simulated TD1S measurement.*Lab derived from hex/);
  assert.equal(await page.locator("#palette-slots .slot").first().getAttribute("aria-label"), "Edit slot 1, PLA Cyan");
  const [solve] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/solve")),
    page.getByRole("button", { name: "Use filament" }).click(),
  ]);
  assert.equal(solve.status(), 200);
  const [first] = solve.request().postDataJSON().filaments;
  assert.equal(first.simulated, true);
  assert.equal(first.name, "Fixture cyan");
  assert.equal(first.manufacturer, "Fixture brand");
  assert.equal(first.material, "PETG");
  assert.deepEqual({ hex: first.hex, lab: first.lab, lab_provenance: first.lab_provenance, td_mm: first.td_mm }, values);
  assert.match(await page.locator("#slot-1-details").textContent(), /Hex estimate.*Simulated TD1S measurement/);
  const denied = await page.request.post(`${url}/api/filaments`, { data: first });
  assert.equal(denied.status(), 422);
  await openSlot(page, 1);
  await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).fill("PLA");
  const [exportSolve] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith("/api/solve")),
    page.getByRole("button", { name: "Use filament" }).click(),
  ]);
  const exportFilament = exportSolve.request().postDataJSON().filaments[0];
  assert.equal(exportFilament.simulated, true);
  const exported = await page.request.post(`${url}/api/swatches`, { data: {
    filaments: [exportFilament], targets: [first.hex], slicer: "orca",
  } });
  assert.equal(exported.status(), 200, await exported.text());
  const key = JSON.parse(execFileSync(process.env.CHROMA_TEST_PYTHON || ".venv/bin/python", ["-c",
    "import io,json,sys,zipfile; print(zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())).read('color-key.json').decode())"],
    { input: await exported.body(), encoding: "utf8" }));
  assert.equal(key.filaments[0].simulated, true);

  const footer = page.locator("footer");
  await footer.getByRole("link", { name: "filamentcolors.xyz" }).waitFor();
  await footer.getByRole("link", { name: "Open Filament Database" }).waitFor();
  await page.locator("#conversion-warning").waitFor();
  assert.match(await page.locator("#conversion-warning").textContent(), /Slicer color previews may differ from the printed result/);
  await page.locator("#conversion-slicer").selectOption("bambu");
  if (await page.locator("#conversion-slicer option:checked").textContent() === "Bambu Studio") {
    await page.getByText(/check the filament mapping in the Send print job dialog/).waitFor();
  }

  await page.route("**/api/scanner", (route) => route.fulfill({ json: {
    available: true, devices: [], simulated: false, message: "No TD1S found. Connect it by USB and refresh devices.",
  } }));
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await page.getByRole("button", { name: "Hardware", exact: true }).click();
  await waitForText(page, "#hardware-status", "No TD1S found");
  assert.equal(await page.locator("#hardware-device").isDisabled(), true);
  await page.getByRole("button", { name: "Close hardware settings" }).click();
  await page.locator("#settings-close").click();
  await openSlot(page, 1);
  await page.getByRole("button", { name: "Measure filament" }).click();
  assert.equal(await page.getByLabel("Local spool label").inputValue(), "browser test spool");
  await waitForText(page, "#scanner-status", "Selected TD1S is unavailable");
  assert.equal(await page.getByRole("button", { name: "Start capture" }).isDisabled(), true);
  assert.equal(starts.length, 1);
}

async function interruptedWorkflow(page) {
  let nextId = 0;
  const cancelled = [];
  const saveRequests = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/save")) saveRequests.push(request);
  });
  const snapshot = (id, state = "running", stability = "stable") => ({
    id, state, simulated: true, device_id: device.id, sample_count: state === "complete" ? 3 : 1,
    target_count: 3, scope_id: "simulated:local:cancel fixture",
    message: { cancelled: "Capture cancelled.", running: "Waiting for filament.", complete: "Capture complete." }[state],
    result: state === "complete" ? { hex: "#486989", lab: [43.21, -1.23, -21.24], td_mm: 3.42, stability, sample_count: 3 } : null,
  });
  let startArrived;
  const lateStart = new Promise((resolve) => { startArrived = resolve; });
  let releaseStart;
  const startDelivery = new Promise((resolve) => { releaseStart = resolve; });
  await page.route("**/api/scanner/captures", async (route) => {
    const id = `capture-${++nextId}`;
    if (nextId === 4) {
      startArrived();
      await startDelivery;
    }
    await route.fulfill({ status: 202, json: { ...snapshot(id), token: `token-${id}` } });
  });
  await page.route("**/api/scanner/captures/capture-1", (route) => route.fulfill({ json: snapshot("capture-1", "complete", "unstable") }));
  await page.route("**/api/scanner/captures/capture-2", (route) => route.fulfill({ json: snapshot("capture-2") }));
  let waitForLatePoll;
  const latePoll = new Promise((resolve) => { waitForLatePoll = resolve; });
  let releaseLatePoll;
  const release = new Promise((resolve) => { releaseLatePoll = resolve; });
  await page.route("**/api/scanner/captures/capture-3", async (route) => {
    waitForLatePoll();
    await release;
    await route.fulfill({ json: snapshot("capture-3", "complete") });
  });
  await page.route("**/api/scanner/captures/*/cancel", (route) => {
    const id = route.request().url().split("/").at(-2);
    cancelled.push({ id, token: route.request().headers()["x-chroma-scanner-token"] });
    return route.fulfill({ json: snapshot(id, "cancelled") });
  });
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: device.id } }));
  await page.goto(url);
  await openSlot(page, 1);
  await openScanner(page, "cancel fixture");
  await page.getByRole("button", { name: "Start capture" }).click();
  await waitForText(page, "#scanner-review-help", "This reading was unstable");
  assert.equal(await page.locator("#scanner-save").isVisible(), false);
  assert.equal(await page.getByLabel("Local spool label").isDisabled(), true);
  await page.getByRole("button", { name: "Rescan" }).click();
  await waitForText(page, "#scanner-sample-count", "1 / 3");
  await page.getByRole("button", { name: "Cancel capture" }).click();
  await waitForText(page, "#scanner-capture-status", "Capture cancelled");
  assert.equal(await page.getByLabel("Local spool label").isEnabled(), true);

  await page.getByRole("button", { name: "Rescan" }).click();
  await latePoll;
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/captures/capture-3/cancel")),
    page.keyboard.press("Escape"),
  ]);
  await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
  await page.getByRole("button", { name: "Close filament editor" }).click();
  await openSlot(page, 2);
  await openScanner(page, "different spool");
  const [lateResponse] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/captures/capture-3")),
    Promise.resolve().then(releaseLatePoll),
  ]);
  await lateResponse.finished();
  assert.equal(await page.locator("#scanner-review").isVisible(), false);
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#F4CC36");
  await page.getByRole("button", { name: "Start capture" }).click();
  await lateStart;
  await page.getByRole("button", { name: "Close measurement" }).click();
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/captures/capture-4/cancel")),
    Promise.resolve().then(releaseStart),
  ]);
  assert.deepEqual(cancelled, [
    { id: "capture-2", token: "token-capture-2" },
    { id: "capture-3", token: "token-capture-3" },
    { id: "capture-4", token: "token-capture-4" },
  ]);
  assert.deepEqual(saveRequests, []);
}

async function publicWorkflow(page) {
  const scannerRequests = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/scanner")) scannerRequests.push(request);
  });
  await page.route("**/api/config", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), scanner_available: false, nix_available: false, persistent_catalogue: false } });
  });
  await page.goto(url);
  await page.locator("#conversion-warning").waitFor();
  await openSlot(page, 1);
  assert.equal(await page.locator("#hardware-settings").isVisible(), false);
  assert.equal(await page.locator("#hardware-settings").evaluate(button => button.hidden), true);
  assert.equal(await page.locator("#measure-filament").isVisible(), false);
  assert.deepEqual(scannerRequests, []);
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    for (const workflow of [simulatedWorkflow, interruptedWorkflow, publicWorkflow]) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await workflow(page);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("Scanner browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
