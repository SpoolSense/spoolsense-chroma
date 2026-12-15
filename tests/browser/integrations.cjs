// Run against a local Chroma server. All printer and remote measurement routes are mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const connectionId = "12345678123456781234567812345678";
const measurementId = "88888888-8888-4888-8888-888888888888";
const scope = "spoolman:0123456789abcdef:spool:17";
// Integrations opens from Settings.
const open = async (page) => {
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await page.getByRole("button", { name: "Integrations", exact: true }).click();
};
const button = (page, name) => page.getByRole("button", { name, exact: true });

async function measurements(page) {
  const writes = [];
  let status = "local";
  let reviews = 0;
  let listReads = 0;
  await page.route("**/api/printers/settings", (route) => route.fulfill({ json: { connections: [] } }));
  await page.route("**/api/inventory/measurements?*", (route) => {
    listReads++;
    return route.fulfill({ json: { measurements: [{
      measurement_id: measurementId, scope_id: scope, spool_id: 17, status,
      message: status === "uncertain" ? "Connection dropped during save." : "Approved locally.",
      hex: "#123456", measured_at: "2026-12-01T08:15:00Z",
    }], has_more: false } });
  });
  await page.route(`**/api/inventory/measurements/${measurementId}/prepare`, (route) => {
    assert.equal(route.request().method(), "POST");
    const token = (++reviews).toString(16).padStart(64, "0");
    return route.fulfill({ json: {
      measurement_id: measurementId, scope_id: scope, spool_id: 17, token,
      values: { chroma_hex: "#123456", chroma_td_mm: 2.3 }, current_values: { chroma_hex: "#010203" },
      missing_fields: status === "local" ? [{ key: "chroma_td_mm", name: "Chroma TD", field_type: "float", unit: "mm" }] : [],
      already_saved: status === "saved",
    } });
  });
  await page.route(`**/api/inventory/measurements/${measurementId}/save`, (route) => {
    writes.push(route.request().postDataJSON());
    if (writes.length === 1) {
      status = "uncertain";
      return route.fulfill({ status: 502, json: { detail: "Connection dropped during save." } });
    }
    status = "saved";
    return route.fulfill({ json: { measurement_id: measurementId, scope_id: scope, status, message: "Verified the measurement on Spoolman." } });
  });

  await page.goto(url);
  await open(page);
  const review = page.locator("#measurement-save-dialog");
  const confirm = review.getByRole("button", { name: "Save to this spool" });
  const consent = review.getByRole("checkbox");
  await button(page, "Review and save to Spoolman").click();
  await review.waitFor();
  assert.match(await review.textContent(), /spool #17/i);
  assert.match(await page.locator("#measurement-save-values").textContent(), /#010203/);
  assert.match(await page.locator("#measurement-save-fields").textContent(), /chroma_td_mm/);
  assert.ok(await confirm.isDisabled());
  assert.equal(await consent.isChecked(), false);
  await consent.check();
  await consent.uncheck();
  assert.ok(await confirm.isDisabled());
  assert.deepEqual(writes, []);
  await consent.check();
  await confirm.click();
  await page.getByText(/Connection dropped during save.*retry/).waitFor();
  assert.deepEqual(writes, [{ token: "1".padStart(64, "0"), create_missing_fields: true }]);
  assert.equal(await confirm.isDisabled(), true);
  await page.reload();
  await open(page);
  await page.locator("#measurement-sync-list").getByText(/uncertain/).waitFor();
  assert.equal(listReads, 2);
  await button(page, "Review and save to Spoolman").click();
  await review.waitFor();
  assert.equal(await consent.isVisible(), false);
  await confirm.click();
  await review.getByText("Verified the measurement on Spoolman.").waitFor();
  await button(page, "Close measurement save").click();
  await button(page, "Review saved measurement").click();
  await review.getByText("This measurement is already saved.").waitFor();
  assert.ok(await confirm.isDisabled());
  assert.deepEqual(writes[1], { token: "2".padStart(64, "0"), create_missing_fields: false });
  assert.equal(writes.length, 2);
}

async function printers(page) {
  const token = "fixture-only-ha-token";
  const entities = ["sensor.fixture_rack_left", "sensor.fixture_rack_center", "sensor.fixture_rack_right"];
  const saves = [];
  const reads = [];
  let saved = [];
  await page.route("**/api/inventory/measurements?*", (route) => route.fulfill({ json: { measurements: [], has_more: false } }));
  await page.route("**/api/printers/settings", (route) => {
    if (route.request().method() === "POST") {
      const { connections } = route.request().postDataJSON();
      saves.push(connections);
      saved = connections.map(({ token: supplied, clear_token, ...connection }) => ({
        ...connection, id: connectionId, auth_configured: Boolean(supplied || (!clear_token && saved[0]?.auth_configured)),
      }));
    }
    return route.fulfill({ json: { connections: saved } });
  });
  await page.route(`**/api/printers/${connectionId}/snapshot`, (route) => {
    reads.push(route.request().method());
    const complete = reads.length > 1;
    const slots = ["#FF1200", "#0A84AA", "#FFFFFF"].map((hex, index) => {
      const unknown = index === 1 && !complete;
      const empty = index === 2 && reads.length > 3;
      return { id: entities[index], position: index + 1, name: ["Left", "Center", "Right"][index],
        state: unknown ? "unknown" : empty ? "empty" : "loaded", observed_at: "2026-12-01T08:15:00Z",
        verified_loaded: false, palette_values: unknown || empty ? null : { hex, lab: null, lab_provenance: null, td_mm: null },
        color_source: unknown ? null : "Home Assistant tray color (fallback)" };
    });
    return route.fulfill({ json: { printer: saved[0], status: complete ? "ready" : "partial",
      fetched_at: "2026-12-01T08:15:00Z", slots, message: "Tray colors have unknown TD." } });
  });

  await page.goto(url);
  await open(page);
  await button(page, "Add printer connection").click();
  await page.getByLabel("Printer name").fill("Fixture AMS");
  await page.getByLabel("Service URL").fill("https://ha.example.invalid");
  await page.getByLabel(/Tray sensor entity IDs/).fill(entities.join("\n"));
  const secret = page.getByLabel("Home Assistant access token");
  assert.equal(await secret.getAttribute("type"), "password");
  await secret.fill(token);
  await button(page, "Save connections").click();
  await page.locator("#printer-snapshots").getByText("Fixture AMS").waitFor();
  assert.equal(saves[0][0].clear_token, false);
  assert.equal(saves[0][0].token, token);
  assert.deepEqual(saves[0][0].entities, entities);
  assert.equal(await secret.inputValue(), "");
  assert.doesNotMatch(await page.locator("#integrations-dialog").textContent(), new RegExp(token));
  const storage = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  assert.doesNotMatch(storage, new RegExp(token));
  await page.reload();
  await open(page);
  assert.match(await secret.getAttribute("placeholder"), /configured/i);
  assert.equal(await secret.inputValue(), "");
  assert.equal(await page.getByLabel(/Tray sensor entity IDs/).inputValue(), entities.join("\n"));
  assert.deepEqual(reads, []);
  const snapshot = page.locator("#printer-snapshots");
  const refresh = snapshot.getByRole("button").first();
  const apply = snapshot.getByRole("button", { name: /replace palette/i });
  const oldPalette = await page.locator("#palette-slots button").allTextContents();
  await refresh.click();
  await snapshot.getByText(/configure the palette manually/i).waitFor();
  const labels = await snapshot.locator("li").allTextContents();
  assert.equal(labels.length, 3);
  assert.match(labels[0], /1.*Left.*loaded.*#FF1200/);
  assert.match(labels[1], /2.*Center.*unknown/);
  assert.match(labels[2], /3.*Right.*loaded.*#FFFFFF/);
  assert.equal(await apply.isVisible(), false);
  assert.deepEqual(await page.locator("#palette-slots button").allTextContents(), oldPalette);
  await refresh.click();
  await apply.click();
  await page.locator("#integrations-dialog").waitFor({ state: "hidden" });
  assert.deepEqual(reads, ["GET", "GET", "GET"]);
  assert.deepEqual(await page.locator("#palette-slots .slot").evaluateAll((slots) => slots.map((slot) => slot.getAttribute("aria-label"))),
    ["Edit slot 1, Left", "Edit slot 2, Center", "Edit slot 3, Right"]);
  await open(page);
  await snapshot.getByRole("button").first().click();
  await snapshot.getByText(/Use occupied slots 1–2/).waitFor();
  assert.match((await snapshot.locator("li").allTextContents())[2], /3.*Right.*empty/);
  await snapshot.getByRole("button", { name: /replace palette/i }).click();
  await page.locator("#integrations-dialog").waitFor({ state: "hidden" });
  assert.deepEqual(await page.locator("#palette-slots .slot").evaluateAll((slots) => slots.map((slot) => slot.getAttribute("aria-label"))),
    ["Edit slot 1, Left", "Edit slot 2, Center"]);
}

async function lastKnownPalette(page) {
  const printer = { id: connectionId, name: "Fixture printer", provider: "middleware",
    url: "https://printer.example.invalid", entities: [] };
  const device = { id: "fixture-inline", label: "Fixture inline TD1S", simulated: false };
  const denied = "The mapped printer slot has no verified loaded Spoolman spool.";
  const calls = [];
  const slots = ["Left", "Right"].map((name, index) => ({
    name, id: name.toLowerCase(), position: index + 1, state: index ? "last_known" : "loaded",
    verified_loaded: !index, spool_id: 16 + index, spool_scope_id: index ? scope : null,
    palette_values: { hex: index ? "#CCEEFF" : "#AB98DC" }, color_source: "Spoolman catalogue color",
  }));
  await page.route("**/api/printers/settings", (route) => route.fulfill({ json: { connections: [printer] } }));
  await page.route("**/api/inventory/measurements?*", (route) => route.fulfill({ json: { measurements: [], has_more: false } }));
  await page.route(`**/api/printers/${connectionId}/snapshot`, (route) => route.fulfill({ json: {
    printer, slots, status: "partial", message: "The right slot has a last-known assignment.",
  } }));
  await page.route("**/api/scanner", (route) => route.fulfill({ json: { available: true, simulated: false, devices: [device] } }));
  await page.route("**/api/scanner/captures", (route) => {
    calls.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: { detail: denied } });
  });
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: device.id } }));
  await page.goto(url);
  await open(page);
  const snapshot = page.locator("#printer-snapshots");
  const refresh = snapshot.getByRole("button", { name: "Read printer slots" });
  const consent = snapshot.getByRole("checkbox", { name: /checked the last-known assignments/ });
  const apply = snapshot.getByRole("button", { name: /Replace palette/ });
  const oldPalette = await page.locator("#palette-slots .slot").allTextContents();
  await refresh.click();
  await consent.waitFor();
  assert.equal(await consent.isChecked(), false);
  assert.ok(await apply.isDisabled());
  await consent.check();
  assert.ok(await apply.isEnabled());
  await refresh.click();
  await consent.waitFor();
  assert.equal(await consent.isChecked(), false);
  assert.ok(await apply.isDisabled());
  assert.deepEqual(await page.locator("#palette-slots .slot").allTextContents(), oldPalette);
  await consent.check();
  await apply.click();
  await page.locator("#integrations-dialog").waitFor({ state: "hidden" });
  await button(page, "Edit slot 2, Right").click();
  assert.equal(await page.getByLabel("Hex color").inputValue(), slots[1].palette_values.hex);
  await button(page, "Measure filament").click();
  const inline = page.getByRole("checkbox", { name: /Inline device/ });
  assert.equal(await inline.isChecked(), false);
  await inline.check();
  await button(page, "Start capture").click();
  await page.locator("#scanner-capture-status").getByText(denied).waitFor();
  assert.deepEqual(calls, [{ device_id: device.id, inline: true }]);
  assert.equal(await page.locator("#scanner-review").isVisible(), false);
}

async function paletteImportValidation(page) {
  const printer = { id: connectionId, name: "Fixture printer", provider: "middleware",
    url: "https://printer.example.invalid", entities: [] };
  let reads = 0;
  let scenario;
  await page.route("**/api/printers/settings", (route) => route.fulfill({ json: { connections: [printer] } }));
  await page.route("**/api/inventory/measurements?*", (route) => route.fulfill({ json: { measurements: [], has_more: false } }));
  await page.route(`**/api/printers/${connectionId}/snapshot`, (route) => {
    reads++;
    const expired = scenario.expire && reads > 1;
    return route.fulfill({ json: { printer, status: expired ? "partial" : "ready", message: "Fixture slots",
      fetched_at: new Date().toISOString(), slots: [1, 2].map((position) => ({
        id: `slot-${position}`, position, name: `Reference ${position}`, state: expired ? "stale" : "loaded",
        palette_values: expired ? null : { hex: "#123456" }, material: position === 1 ? "P".repeat(scenario.length) : "PLA",
        observed_at: new Date().toISOString(), color_source: "Fixture color",
      })) } });
  });
  for (scenario of [{ expire: true, length: 3 }, { expire: false, length: 81 }, { expire: false, length: 80 }]) {
    reads = 0;
    await page.goto(url);
    await page.locator("#palette-slots .slot").first().waitFor();
    const previous = await page.locator("#palette-slots .slot").allTextContents();
    await open(page);
    await button(page, "Read printer slots").click();
    await button(page, "Replace palette with these slots").click();
    if (scenario.expire || scenario.length > 80) {
      await page.locator("#printer-snapshots").getByText(scenario.expire ? /changed or expired/ : /Slot 1.*longer than 80/).waitFor();
      assert.deepEqual(await page.locator("#palette-slots .slot").allTextContents(), previous);
      assert.ok(await page.locator("#integrations-dialog").isVisible());
    } else {
      await page.locator("#integrations-dialog").waitFor({ state: "hidden" });
      assert.deepEqual(await page.locator("#palette-slots .slot").evaluateAll((slots) => slots.map((slot) => slot.getAttribute("aria-label"))),
        [`Edit slot 1, ${"P".repeat(80)} Reference 1`, "Edit slot 2, PLA Reference 2"]);
      await button(page, `Edit slot 1, ${"P".repeat(80)} Reference 1`).click();
      assert.equal(await page.locator("#edit-dialog").getByLabel("Material", { exact: true }).inputValue(), "P".repeat(80));
    }
    assert.equal(reads, 2);
  }
}

async function inlineCapture(page) {
  const device = { id: "fixture-inline", label: "Fixture inline TD1S", simulated: false };
  const mapping = { device_id: device.id, connection_id: connectionId, slot_id: "toolhead-2" };
  const measurements = { hex: "#66BB99", td_mm: 2.25, lab: [70, -25, 4], lab_provenance: "derived" };
  const printer = { id: connectionId, name: "Fixture Klipper", provider: "middleware", url: "https://printer.example.invalid", entities: [] };
  function spool(id, name) {
    return { source: "spoolman", spool_id: id, name, material: "PLA", manufacturer: "Fixture brand",
      filament_id: id + 10, spool_scope_id: `spoolman:0123456789abcdef:spool:${id}`,
      filament_scope_id: `spoolman:0123456789abcdef:filament:${id + 10}`,
      catalog_hex: "#123456", color_source: "Spoolman catalogue color", warnings: [],
      palette_values: { hex: "#123456", lab: null, lab_provenance: null, td_mm: null } };
  }
  const desk = spool(6, "Desk selection");
  const actual = spool(17, "Loaded spool");
  const replacement = spool(18, "Replacement spool");
  let mappings = [];
  let captureCount = 0;
  const starts = [];
  const approvals = [];
  await page.route("**/api/inventory/measurements?*", (route) => route.fulfill({ json: { measurements: [], has_more: false } }));
  await page.route("**/api/printers/settings", (route) => route.fulfill({ json: { connections: [printer] } }));
  await page.route(`**/api/printers/${connectionId}/snapshot`, (route) => route.fulfill({ json: {
    status: "ready", message: "Fresh fixture slots", slots: [{ id: mapping.slot_id, name: "Tool 2", position: 2, state: "loaded" }],
  } }));
  await page.route("**/api/scanner", (route) => route.fulfill({ json: { available: true, simulated: false, devices: [device] } }));
  await page.route("**/api/scanner/settings", (route) => {
    if (route.request().method() === "POST") mappings = route.request().postDataJSON().mappings;
    return route.fulfill({ json: { mappings } });
  });
  await page.route("**/api/inventory/spools?*", (route) => route.fulfill({ json: { spools: [desk], total: 1, has_more: false } }));
  await page.route("**/api/inventory/spools/6", (route) => route.fulfill({ json: desk }));
  await page.route("**/api/scanner/captures", (route) => {
    starts.push(route.request().postDataJSON());
    captureCount++;
    const target = captureCount === 1 ? actual : replacement;
    return route.fulfill({ status: 202, json: {
      id: `capture-${captureCount}`, state: "complete", token: `fixture-owner-${captureCount}`, device_id: device.id,
      simulated: false, scope_id: target.spool_scope_id, inventory_spool: target,
      inline_binding: { ...mapping, printer_name: printer.name, slot_name: "Tool 2", printer_scope_id: "printer:fixture" },
      sample_count: 3, target_count: 3, result: { ...measurements, stability: "stable", sample_count: 3 },
    } });
  });
  await page.route("**/api/scanner/captures/*/save", (route) => {
    approvals.push(route.request().headers()["x-chroma-scanner-token"]);
    if (approvals.length === 1) {
      return route.fulfill({ status: 409, json: { detail: "The inline printer or loaded spool changed. Review the reading and capture again." } });
    }
    return route.fulfill({ json: { measurement: { id: measurementId, scope_id: replacement.spool_scope_id }, palette_values: measurements } });
  });
  await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: device.id } }));
  await page.goto(url);
  await open(page);
  await button(page, "Add inline device").click();
  await page.getByLabel("Inline TD1S device").selectOption(device.id);
  await page.locator("#inline-mappings").getByLabel(/^Printer connection/).selectOption(connectionId);
  await page.locator("#inline-mappings").getByLabel(/^Physical slot/).selectOption(mapping.slot_id);
  await button(page, "Save inline mappings").click();
  await page.locator("#inline-status").filter({ hasText: /Inline mappings saved/ }).waitFor();
  assert.deepEqual(mappings, [mapping]);
  await button(page, "Close integrations").click();
  await page.locator("#settings-close").click();
  await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
  await button(page, "Choose from Spoolman").click();
  await page.getByRole("button", { name: /Desk selection/ }).click();
  await page.locator("#inventory-picker").waitFor({ state: "hidden" });
  await button(page, "Measure filament").click();
  const identity = page.locator("#scanner-inventory-spool");
  assert.match(await identity.textContent(), /#6.*Desk selection/);
  await page.getByRole("checkbox", { name: /Inline device/ }).check();
  assert.equal(await identity.isVisible(), false);
  await button(page, "Start capture").click();
  await identity.filter({ hasText: /#17.*Loaded spool.*Fixture Klipper.*Tool 2/ }).waitFor();
  const save = button(page, "Save measurement and use color");
  await save.click();
  await page.locator("#scanner-capture-status").filter({ hasText: /loaded spool changed/ }).waitFor();
  assert.ok(await page.locator("#scanner-dialog").isVisible());
  assert.ok(await page.locator("#scanner-review").isVisible());
  assert.equal(await page.locator("#scanner-scope").textContent(), actual.spool_scope_id);
  assert.equal(await page.locator("#filament-name").inputValue(), desk.name);
  await button(page, "Rescan").click();
  await identity.filter({ hasText: /#18.*Replacement spool/ }).waitFor();
  await save.click();
  await page.locator("#scanner-dialog").waitFor({ state: "hidden" });
  assert.deepEqual(starts, Array.from({ length: 2 }, () => ({ device_id: device.id, inline: true })));
  assert.deepEqual(approvals, ["fixture-owner-1", "fixture-owner-2"]);
  assert.equal(await page.locator("#filament-name").inputValue(), replacement.name);
  assert.equal(await page.getByLabel("Hex color").inputValue(), measurements.hex);
  assert.match(await page.locator("#editor-inventory").textContent(), /Spool #18.*Local spool measurement/);
}

async function settingsWrites(page) {
  const protectedPrinter = { id: connectionId, name: "Existing printer", provider: "middleware",
    url: "https://printer.example.invalid", entities: [], auth_configured: false };
  let failSettings = true;
  let finishWrite;
  const holding = new Promise((resolve) => { finishWrite = resolve; });
  const writes = [];
  await page.route("**/api/inventory/measurements?*", (route) => route.fulfill({ json: { measurements: [], has_more: false } }));
  await page.route("**/api/scanner", (route) => route.fulfill({ json: { available: true, devices: [] } }));
  await page.route("**/api/scanner/settings", (route) => {
    if (route.request().method() === "POST") writes.push("inline");
    return route.fulfill({ json: { mappings: [] } });
  });
  await page.route("**/api/rfid/settings", (route) => {
    if (route.request().method() === "POST") writes.push("reader");
    return route.fulfill({ json: { broker_port: 1883, transport: null } });
  });
  await page.route("**/api/printers/settings", async (route) => {
    if (failSettings) return route.fulfill({ status: 503, json: { detail: "Could not load printer settings." } });
    if (route.request().method() === "POST") {
      writes.push("printers");
      assert.equal(route.request().postDataJSON().connections[0].id, protectedPrinter.id);
      await holding;
    }
    return route.fulfill({ json: { connections: [protectedPrinter] } });
  });

  await page.goto(url);
  await open(page);
  await page.locator("#printer-settings-status").filter({ hasText: "Could not load printer settings." }).waitFor();
  const save = button(page, "Save connections");
  const close = button(page, "Close integrations");
  assert.ok(await save.isDisabled());
  assert.ok(await button(page, "Add printer connection").isDisabled());
  assert.ok(await close.isEnabled());
  // A failed read has not populated the editable snapshot. The submit handler must refuse it too.
  const requests = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/api\/(?:printers|rfid|scanner)\/settings$/.test(request.url())) requests.push(request.url());
  });
  await save.dispatchEvent("click");
  await close.click();
  failSettings = false;
  await open(page);
  await page.locator("#printer-snapshots h4").filter({ hasText: protectedPrinter.name }).waitFor();
  assert.deepEqual(requests, []);
  await page.waitForFunction(() => !document.querySelector("#inline-save").disabled && !document.querySelector("#rfid-save").disabled);
  const pending = page.waitForRequest((request) => request.method() === "POST" && request.url().endsWith("/api/printers/settings"));
  await save.click();
  await pending;
  try {
    await button(page, "Save inline mappings").click();
    // Covers keyboard/form submission as well as ordinary clicks on a different panel.
    await page.locator("#rfid-settings-form").evaluate((form) => form.requestSubmit());
    await page.keyboard.press("Escape");
    assert.ok(await page.locator("#integrations-dialog").isVisible());
    assert.ok(await close.isDisabled());
  } finally { finishWrite(); }
  await page.locator("#printer-settings-status").filter({ hasText: "Printer connections saved." }).waitFor();
  assert.deepEqual(writes, ["printers"]);
  assert.equal(requests.length, 1);
  await close.click();
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    for (const workflow of [measurements, printers, lastKnownPalette, paletteImportValidation, inlineCapture, settingsWrites]) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await workflow(page);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("Integration browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
