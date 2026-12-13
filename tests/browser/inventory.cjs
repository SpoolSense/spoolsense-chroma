// Start a local Chroma server. Inventory and inventory-bound captures are mocked.
// With Playwright installed, run `node tests/browser/inventory.cjs`.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const device = { id: "fixture-td1s", label: "Fixture scanner", simulated: false };
const values = { hex: "#317288", lab: [43, -11, -18], lab_provenance: "measured", td_mm: 3.2 };

function spool(id, overrides = {}) {
  return {
    source: "spoolman", spool_id: id, filament_id: id + 100, name: `Fixture spool ${id}`,
    manufacturer: "Fixture brand", material: "PLA", remaining_weight_g: 242.5,
    catalog_hex: "#4086AD", measured_hex: null, measured_hex_scope: null, td_mm: null, td_scope: null,
    spool_scope_id: `spoolman:fixture:spool:${id}`, filament_scope_id: `spoolman:fixture:filament:${id + 100}`,
    palette_values: { hex: "#4086AD", lab: null, lab_provenance: null, td_mm: null },
    color_source: "Spoolman catalogue color", local_measurement_id: null, warnings: [], ...overrides,
  };
}

function waitForText(page, selector, text) {
  return page.waitForFunction(([selector, text]) => document.querySelector(selector)?.textContent.includes(text), [selector, text]);
}

function openSlot(page, slot) {
  return page.getByRole("button", { name: new RegExp(`^Edit slot ${slot},`) }).click();
}

function openPicker(page) {
  return page.getByRole("button", { name: "Choose from Spoolman", exact: true }).click();
}

function deferred() {
  let resolve;
  const promise = new Promise((release) => { resolve = release; });
  return { promise, resolve };
}

async function publicWorkflow(page) {
  const inventoryRequests = [];
  await page.route("**/api/inventory/**", (route) => {
    inventoryRequests.push(route.request().url());
    return route.abort();
  });
  await page.route("**/api/config", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), inventory_available: false } });
  });
  await page.goto(url);
  await page.locator("#conversion-warning").waitFor();
  await openSlot(page, 1);
  assert.equal(await page.locator("#inventory-settings").isVisible(), false);
  assert.equal(await page.locator("#choose-inventory").isVisible(), false);
  assert.deepEqual(inventoryRequests, []);
}

async function connectionWorkflow(page) {
  const serverUrl = "https://inventory.example.invalid";
  const fixtureToken = "fixture-bearer-token";
  const tests = [];
  const saves = [];
  const saveArrived = deferred();
  const saveDelivery = deferred();
  let saved = { url: "", auth_configured: false, source: "default" };
  let available = false;
  await page.route("**/api/inventory/settings/test", (route) => {
    const draft = route.request().postDataJSON();
    tests.push(draft);
    return route.fulfill({ json: {
      configured: Boolean(draft.url), available,
      auth_configured: !draft.clear_token && Boolean(draft.token || (draft.url === saved.url && saved.auth_configured)),
      message: available ? "Connected to Spoolman. Inventory access is read-only." : "Could not reach Spoolman.",
    } });
  });
  await page.route("**/api/inventory/settings", async (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: saved });
    const draft = route.request().postDataJSON();
    saves.push(draft);
    if (saves.length === 1) {
      saveArrived.resolve();
      await saveDelivery.promise;
      return route.fulfill({ status: 503, json: { detail: "Could not write Spoolman settings." } });
    }
    saved = {
      url: draft.url, source: "saved",
      auth_configured: Boolean(draft.url && !draft.clear_token && (draft.token || (draft.url === saved.url && saved.auth_configured))),
    };
    return route.fulfill({ json: {
      ...saved, message: saved.url ? "Spoolman settings saved. Changes are active now." : "Spoolman disconnected. Settings saved.",
    } });
  });
  let configured = false;
  await page.route("**/api/inventory/spools?*", (route) => route.fulfill({
    status: configured ? 502 : 503,
    json: { detail: configured ? "Could not reach Spoolman." : "Spoolman is not configured." },
  }));
  await page.goto(url);
  const settings = page.getByRole("button", { name: "Spoolman", exact: true });
  const close = page.getByRole("button", { name: "Close Spoolman settings" });
  const service = page.getByLabel("Spoolman URL");
  const token = page.getByLabel("Bearer token (optional)", { exact: true });
  const clear = page.getByLabel("Clear configured token");
  const test = page.getByRole("button", { name: "Test connection" });
  const save = page.getByRole("button", { name: "Save settings" });
  const status = page.locator("#inventory-connection");
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) {
    await page.locator("#settings-open").click();
  }
  await settings.click();
  await waitForText(page, "#inventory-connection", "Spoolman is unconfigured.");
  assert.deepEqual(tests, []);
  assert.equal(await service.inputValue(), "");
  assert.equal(await token.getAttribute("type"), "password");
  assert.equal(await clear.isVisible(), false);
  await service.fill(serverUrl);
  await token.fill(fixtureToken);
  await test.click();
  await waitForText(page, "#inventory-connection", "Spoolman is offline.");
  assert.match(await status.textContent(), /Could not reach Spoolman/);
  assert.deepEqual(tests, [{ url: serverUrl, token: fixtureToken, clear_token: false }]);
  assert.deepEqual(saves, []);

  available = true;
  await test.click();
  await waitForText(page, "#inventory-connection", "Connected to Spoolman.");
  await waitForText(page, "#inventory-connection", "Server authentication configured.");
  await close.click();
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) {
    await page.locator("#settings-open").click();
  }
  await settings.click();
  await waitForText(page, "#inventory-connection", "Spoolman is unconfigured.");
  assert.equal(await service.inputValue(), "");
  assert.equal(await token.inputValue(), "");

  available = false;
  await service.fill(serverUrl);
  await token.fill(fixtureToken);
  await save.click();
  await saveArrived.promise;
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#inventory-settings-dialog").isVisible(), true);
  for (const control of [close, service, token, test, save]) assert.equal(await control.isDisabled(), true);
  saveDelivery.resolve();
  await waitForText(page, "#inventory-connection", "Could not write Spoolman settings.");
  assert.equal(await service.inputValue(), serverUrl);
  assert.equal(await token.inputValue(), fixtureToken);
  await save.click();
  await waitForText(page, "#inventory-connection", "Changes are active now.");
  assert.deepEqual(saves, Array.from({ length: 2 }, () => ({ url: serverUrl, token: fixtureToken, clear_token: false })));
  assert.equal(await token.inputValue(), "");
  assert.equal(await token.getAttribute("placeholder"), "Token configured");
  assert.equal(await clear.isVisible(), true);
  assert.doesNotMatch(await page.locator("#inventory-settings-dialog").textContent(), new RegExp(fixtureToken));
  assert.doesNotMatch(JSON.stringify(await page.evaluate(() => ({ local: { ...localStorage }, session: { ...sessionStorage } }))), new RegExp(fixtureToken));

  await page.reload();
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) {
    await page.locator("#settings-open").click();
  }
  await settings.click();
  await waitForText(page, "#inventory-connection", "Using saved Spoolman settings.");
  assert.equal(await service.inputValue(), serverUrl);
  assert.equal(await token.inputValue(), "");
  await test.click();
  await waitForText(page, "#inventory-connection", "Server authentication configured.");
  assert.deepEqual(tests.at(-1), { url: serverUrl, token: null, clear_token: false });
  await token.fill(fixtureToken);
  await clear.check();
  assert.equal(await token.isDisabled(), true);
  await save.click();
  await waitForText(page, "#inventory-connection", "Changes are active now.");
  assert.deepEqual(saves.at(-1), { url: serverUrl, token: null, clear_token: true });
  assert.equal(await token.inputValue(), "");
  assert.equal(await clear.isVisible(), false);
  await service.fill("");
  await save.click();
  await waitForText(page, "#inventory-connection", "Spoolman disconnected.");
  assert.deepEqual(saves.at(-1), { url: "", token: null, clear_token: false });
  await close.click();

  await page.locator("#settings-close").click();
  await openSlot(page, 1);
  for (const state of [false, true]) {
    configured = state;
    await openPicker(page);
    await waitForText(page, "#inventory-results-status", configured ? "Could not reach Spoolman." : "Spoolman is not configured.");
    await page.getByRole("button", { name: "Close Spoolman picker" }).click();
    assert.equal(await page.getByLabel("Hex color").inputValue(), "#009BAF");
  }
}

async function staleSettingsWorkflow(page) {
  const firstLoadArrived = deferred();
  const firstLoadDelivery = deferred();
  const testArrived = deferred();
  const testDelivery = deferred();
  const serverUrl = "https://inventory.example.invalid";
  const draftUrl = "https://draft.example.invalid";
  const updatedUrl = "https://new-draft.example.invalid";
  let loads = 0;
  await page.route("**/api/inventory/settings", async (route) => {
    if (++loads === 1) {
      firstLoadArrived.resolve();
      await firstLoadDelivery.promise;
      return route.fulfill({ json: { url: "", auth_configured: false, source: "default", message: "Old settings response." } });
    }
    return route.fulfill({ json: { url: serverUrl, auth_configured: true, source: "environment" } });
  });
  await page.route("**/api/inventory/settings/test", async (route) => {
    const { url } = route.request().postDataJSON();
    if (url === draftUrl) {
      testArrived.resolve();
      await testDelivery.promise;
    }
    return route.fulfill({ json: {
      configured: true, available: true, auth_configured: false, message: url === draftUrl ? "Old test response." : "Current test response.",
    } });
  });
  await page.goto(url);
  const settings = page.getByRole("button", { name: "Spoolman", exact: true });
  const service = page.getByLabel("Spoolman URL");
  const test = page.getByRole("button", { name: "Test connection" });
  const status = page.locator("#inventory-connection");
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) {
    await page.locator("#settings-open").click();
  }
  await settings.click();
  await firstLoadArrived.promise;
  assert.equal(await service.isDisabled(), true);
  await page.keyboard.press("Escape");
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) {
    await page.locator("#settings-open").click();
  }
  await settings.click();
  await waitForText(page, "#inventory-connection", "Using Spoolman settings from the server environment.");
  assert.equal(await service.inputValue(), serverUrl);
  await service.fill(draftUrl);
  const [oldLoad] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/inventory/settings")),
    Promise.resolve().then(firstLoadDelivery.resolve),
  ]);
  await oldLoad.finished();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  assert.equal(await service.inputValue(), draftUrl);
  assert.equal(await status.textContent(), "");
  await test.click();
  await testArrived.promise;
  assert.equal(await test.isDisabled(), true);
  await service.fill(updatedUrl);
  await test.click();
  await waitForText(page, "#inventory-connection", "Current test response.");
  const [oldTest] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/inventory/settings/test")),
    Promise.resolve().then(testDelivery.resolve),
  ]);
  await oldTest.finished();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  assert.equal(await service.inputValue(), updatedUrl);
  assert.equal(await status.textContent(), "Current test response.");
}

async function selectionWorkflow(page) {
  const queries = [];
  const selected = spool(26, {
    name: "Fresh inventory name", measured_hex: "#306F7E", measured_hex_scope: "filament", td_mm: 2.1, td_scope: "spool",
    color_source: "Local spool measurement", local_measurement_id: "fixture-local-reading", palette_values: values,
  });
  await page.route("**/api/inventory/spools?*", (route) => {
    const query = Object.fromEntries(new URL(route.request().url()).searchParams);
    queries.push(query);
    const spools = query.offset === "0" ? Array.from({ length: 25 }, (_, index) => spool(index + 1)) : [spool(26)];
    return route.fulfill({ json: { spools, total: 26, has_more: query.offset === "0" } });
  });
  let details = 0;
  await page.route("**/api/inventory/spools/26", (route) => {
    details += 1;
    if (details === 1) return route.fulfill({ status: 502, json: { detail: "Could not reach Spoolman." } });
    if (details === 2) return route.fulfill({ json: { ...selected, spool_scope_id: "spoolman:replacement:spool:26" } });
    return route.fulfill({ json: selected });
  });
  await page.goto(url);
  await openSlot(page, 1);
  await openPicker(page);
  await waitForText(page, "#inventory-results-status", "Showing 25 of 26 spools.");
  await page.getByLabel("Search inventory").fill("Fixture");
  await page.getByLabel("Filter inventory by brand").fill("Fixture brand");
  await page.getByLabel("Filter inventory by material").fill("PLA");
  await page.getByRole("button", { name: "Load more spools" }).click();
  await waitForText(page, "#inventory-results-status", "Showing 26 of 26 spools.");
  assert.deepEqual(queries.slice(-2), ["0", "25"].map((offset) => ({ q: "Fixture", brand: "Fixture brand", material: "PLA", limit: "25", offset })));
  assert.equal(await page.locator("#inventory-results button").count(), 26);
  const row = page.getByRole("button", { name: /Fixture spool 26/ });
  assert.match(await row.textContent(), /Spool #26.*Filament #126.*242\.5 g remaining.*Spoolman catalogue #4086AD/);
  await row.click();
  await waitForText(page, "#inventory-selection", "Could not load spool #26.");
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#009BAF");
  await row.click();
  await waitForText(page, "#inventory-selection", "Spoolman inventory changed. Search again to select this spool.");
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#009BAF");
  await page.getByRole("button", { name: "Close Spoolman picker" }).click();
  await openPicker(page);
  await page.getByRole("button", { name: "Load more spools" }).click();
  await row.click();
  await page.locator("#inventory-picker").waitFor({ state: "hidden" });
  assert.equal(details, 3);
  assert.equal(await page.getByLabel("Name", { exact: true }).inputValue(), "Fresh inventory name");
  assert.equal(await page.getByLabel("Hex color").inputValue(), values.hex);
  assert.match(await page.locator("#editor-inventory").textContent(), /catalogue #4086AD.*filament optical hex #306F7E.*spool optical TD 2\.1 mm.*Local spool measurement.*#317288.*TD 3\.2 mm/);
  assert.match(await page.locator("#editor-color-source").textContent(), /Local spool measurement.*measured CIELAB/);
  assert.equal(await page.locator("#palette-slots .slot").first().getAttribute("aria-label"), "Edit slot 1, PLA Cyan");
  const [solve] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/solve")),
    page.getByRole("button", { name: "Use filament" }).click(),
  ]);
  assert.equal(solve.status(), 200);
  assert.deepEqual(solve.request().postDataJSON().filaments[0], {
    name: selected.name, manufacturer: selected.manufacturer, material: selected.material, ...values,
  });
  await page.locator("#advanced-toggle").click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: /Recipe JSON/ }).click(),
  ]);
  const plan = JSON.parse(await readFile(await download.path(), "utf8"));
  assert.deepEqual(plan.filaments[0].inventory, selected);
}

async function staleWorkflow(page) {
  const searchArrived = deferred();
  const searchDelivery = deferred();
  const detailArrived = deferred();
  const detailDelivery = deferred();
  await page.route("**/api/inventory/spools?*", async (route) => {
    const query = new URL(route.request().url()).searchParams.get("q");
    if (query === "old") {
      searchArrived.resolve();
      await searchDelivery.promise;
    }
    await route.fulfill({ json: { spools: [spool(query === "old" ? 1 : 2)], total: null, has_more: false } });
  });
  await page.route("**/api/inventory/spools/2", async (route) => {
    detailArrived.resolve();
    await detailDelivery.promise;
    await route.fulfill({ json: spool(2) });
  });
  await page.goto(url);
  await openSlot(page, 1);
  await openPicker(page);
  const search = page.getByLabel("Search inventory");
  await search.fill("old");
  await searchArrived.promise;
  await search.fill("new");
  const row = page.getByRole("button", { name: /Fixture spool 2/ });
  await row.waitFor();
  const [staleSearch] = await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).searchParams.get("q") === "old"),
    Promise.resolve().then(searchDelivery.resolve),
  ]);
  await staleSearch.finished();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  assert.equal(await page.getByRole("button", { name: /Fixture spool 1/ }).count(), 0);
  await row.click();
  await detailArrived.promise;
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Close filament editor" }).click();
  await openSlot(page, 2);
  await openPicker(page);
  const [staleDetail] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/inventory/spools/2")),
    Promise.resolve().then(detailDelivery.resolve),
  ]);
  await staleDetail.finished();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  assert.equal(await page.locator("#inventory-picker").isVisible(), true);
  await page.getByRole("button", { name: "Close Spoolman picker" }).click();
  assert.equal(await page.getByLabel("Hex color").inputValue(), "#F4CC36");
}

async function scannerWorkflow(page) {
  const missing = spool(7, {
    catalog_hex: null, palette_values: null, color_source: "No usable color",
    warnings: ["Multicolor filament has no single catalogue color."],
  });
  let currentSpool = missing;
  const replacement = { ...missing, spool_scope_id: "spoolman:replacement:spool:7", filament_scope_id: "spoolman:replacement:filament:107" };
  const inventorySpool = { spool_id: 7, filament_id: 107, name: "Refreshed physical spool", manufacturer: missing.manufacturer, material: missing.material };
  const inventoryRequests = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/inventory/")) inventoryRequests.push(request.method());
  });
  await page.route("**/api/inventory/spools?*", (route) => route.fulfill({ json: { spools: [currentSpool], total: 1, has_more: false } }));
  await page.route("**/api/inventory/spools/7", (route) => route.fulfill({ json: currentSpool }));
  await page.route("**/api/scanner", (route) => route.fulfill({ json: { available: true, simulated: false, devices: [device] } }));
  await page.route("**/api/scanner/captures", (route) => {
    if (route.request().postDataJSON().inventory_scope_id !== replacement.spool_scope_id) {
      currentSpool = replacement;
      return route.fulfill({ status: 409, json: { detail: "Inventory changed. Select the spool again before measuring." } });
    }
    return route.fulfill({ status: 202, json: {
      id: "fixture-capture", state: "complete", token: "fixture-token", device_id: device.id,
      scope_id: replacement.spool_scope_id, simulated: false, inventory_spool: inventorySpool,
      target_count: 3, sample_count: 3, result: { ...values, stability: "stable", sample_count: 3 },
    } });
  });
  await page.route("**/api/scanner/captures/fixture-capture/save", (route) => route.fulfill({ json: {
    measurement: { id: "fixture-local-capture", scope_id: replacement.spool_scope_id }, palette_values: values,
  } }));
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: device.id } }));
  await page.goto(url);
  await openSlot(page, 1);
  await openPicker(page);
  await page.getByRole("button", { name: /Multicolor filament.*Select for measurement/ }).click();
  await page.locator("#inventory-picker").waitFor({ state: "hidden" });
  await waitForText(page, "#editor-color-source", "No usable color");
  const hex = page.getByLabel("Hex color");
  assert.equal(await hex.inputValue(), "");
  await page.getByRole("button", { name: "Use filament" }).click();
  assert.equal(await page.locator("#edit-dialog").isVisible(), true);
  await page.getByRole("button", { name: "Measure filament" }).click();
  await page.getByRole("button", { name: "Start capture" }).click();
  await waitForText(page, "#scanner-capture-status", "Inventory changed. Select the spool again before measuring.");
  assert.equal(await page.locator("#scanner-save").isVisible(), false);
  await page.getByRole("button", { name: "Close measurement" }).click();
  assert.equal(await hex.inputValue(), "");
  await openPicker(page);
  await page.getByRole("button", { name: /Multicolor filament.*Select for measurement/ }).click();
  await page.locator("#inventory-picker").waitFor({ state: "hidden" });
  await hex.fill("#438F70");
  await page.getByLabel("Name", { exact: true }).fill("My palette alias");
  await page.getByRole("button", { name: "Measure filament" }).click();
  assert.equal(await page.getByLabel("Local spool label").isVisible(), false);
  assert.match(await page.locator("#scanner-inventory-spool").textContent(), /Spoolman spool #7.*Fixture spool 7/);
  const [start] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/scanner/captures")),
    page.getByRole("button", { name: "Start capture" }).click(),
  ]);
  assert.deepEqual(start.request().postDataJSON(), {
    device_id: device.id, inventory_spool_id: 7, inventory_scope_id: replacement.spool_scope_id,
  });
  await waitForText(page, "#scanner-inventory-spool", "Refreshed physical spool");
  assert.equal(await page.locator("#scanner-scope").textContent(), replacement.spool_scope_id);
  await waitForText(page, "#scanner-review-help", "Chroma's local measurement ledger");
  await page.getByRole("button", { name: "Save measurement and use color" }).click();
  await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
  assert.equal(await hex.inputValue(), values.hex);
  assert.equal(await page.getByLabel("Name", { exact: true }).inputValue(), "My palette alias");
  await waitForText(page, "#editor-inventory", "Local spool measurement");
  assert.deepEqual(inventoryRequests, ["GET", "GET", "GET", "GET"]);
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    for (const workflow of [publicWorkflow, connectionWorkflow, staleSettingsWorkflow, selectionWorkflow, staleWorkflow, scannerWorkflow]) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await workflow(page);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("Inventory browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
