// Run against a local Chroma server. RFID reader and inventory responses are mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const button = (page, name) => page.getByRole("button", { name, exact: true });

async function privateSettings(page) {
  const password = "fixture-mqtt-password";
  const namespace = "spoolman:0123456789abcdef";
  const writes = [];
  let saved = { broker_port: 1883, password_configured: false, spoolman_namespace: namespace };
  await page.route("**/api/rfid/settings", (route) => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      writes.push(body);
      const { broker_password, clear_password, ...configuration } = body;
      saved = {
        ...configuration,
        password_configured: !clear_password && Boolean(broker_password || saved.password_configured),
        spoolman_namespace: namespace,
        message: "RFID settings saved.",
      };
    }
    return route.fulfill({ json: saved });
  });
  await page.goto(url);
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await button(page, "Integrations").click();
  await page.getByLabel(/Scanner device ID/).fill("aabbcc");
  await page.getByLabel("Scanner host and optional port").fill("scanner.example.invalid");
  await page.getByLabel(/MQTT broker host/).fill("broker.example.invalid");
  await page.getByLabel("MQTT username").fill("fixture-user");
  const secret = page.locator("#rfid-password");
  assert.equal(await secret.getAttribute("type"), "password");
  await secret.fill(password);
  await page.getByLabel(/trust its spool IDs/).check();
  await button(page, "Save reader settings").click();
  await page.locator("#rfid-settings-status").filter({ hasText: "RFID settings saved." }).waitFor();
  assert.equal(writes[0].broker_password, password);
  assert.equal(writes[0].trust_spoolman_ids, true);
  assert.equal(writes[0].spoolman_namespace, namespace);
  assert.equal(await secret.inputValue(), "");
  assert.match(await secret.getAttribute("placeholder"), /Password configured/);
  assert.doesNotMatch(await page.locator("#integrations-dialog").textContent(), new RegExp(password));
  const browserStorage = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  assert.doesNotMatch(browserStorage, new RegExp(password));
  await button(page, "Close integrations").click();
  await page.reload();
  if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
  await button(page, "Integrations").click();
  await page.locator('#rfid-password[placeholder*="configured"]').waitFor();
  assert.equal(await secret.inputValue(), "");
  assert.equal(await page.getByLabel("MQTT username").inputValue(), "fixture-user");
  assert.equal(await page.getByLabel(/trust its spool IDs/).isChecked(), true);
  await page.getByLabel("Clear saved MQTT password").check();
  await button(page, "Save reader settings").click();
  await page.locator('#rfid-password[placeholder=""]').waitFor();
  assert.equal(writes[1].broker_password, null);
  assert.equal(writes[1].clear_password, true);
  assert.equal(writes[1].trust_spoolman_ids, true);

  const trust = page.getByLabel(/trust its spool IDs/);
  await page.getByLabel("Scanner host and optional port").fill("other-scanner.example.invalid");
  assert.equal(await trust.isChecked(), true);
  await page.getByLabel(/Scanner device ID/).fill("112233");
  assert.equal(await trust.isChecked(), false);
  await trust.check();
  await page.getByLabel("MQTT port").fill("1884");
  assert.equal(await trust.isChecked(), false);
  await button(page, "Save reader settings").click();
  assert.equal(writes[2].trust_spoolman_ids, false);
  assert.equal(writes[2].spoolman_namespace, undefined);
}

function spool(id, name, hex) {
  return {
    source: "spoolman", spool_id: id, filament_id: id + 10, name,
    manufacturer: "Fixture brand", material: "PLA", catalog_hex: hex,
    spool_scope_id: `spoolman:0123456789abcdef:spool:${id}`,
    filament_scope_id: `spoolman:0123456789abcdef:filament:${id + 10}`,
    palette_values: { hex, lab: null, lab_provenance: null, td_mm: null },
    color_source: "Spoolman catalogue color", warnings: [],
  };
}

async function deskIdentity(page) {
  const first = spool(7, "First spool", "#667788");
  const replacement = spool(8, "Replacement spool", "#7690AB");
  const absent = { state: "absent", present: false, spool: null, message: "No tag present." };
  const unknown = { state: "present", present: true, spool: null, message: "Tag detected.", resolution: "unknown", resolution_message: "Unknown spool. Select a spool manually." };
  const present = (item, reading_id) => ({ state: "present", present: true, spool: item, reading_id, message: "Tag detected.", resolution: "native_uid" });
  let latest = absent;
  let refreshIdentity = null;
  let refreshCount = 0;
  await page.route("**/api/rfid/identity*", (route) => {
    assert.equal(route.request().method(), "GET");
    const refresh = new URL(route.request().url()).searchParams.get("refresh") === "true";
    if (refresh) refreshCount++;
    return route.fulfill({ json: refresh && refreshIdentity ? refreshIdentity : latest });
  });
  await page.goto(url);
  await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
  const name = page.getByLabel("Name", { exact: true });
  const originalName = await name.inputValue();
  const status = page.locator("#rfid-status");
  const summary = page.locator("#rfid-spool");
  const use = button(page, "Use this spool");
  await button(page, "Identify desk spool").click();
  await status.filter({ hasText: "No tag present." }).waitFor();
  assert.equal(await summary.textContent(), "");
  assert.equal(await use.isDisabled(), true);

  latest = present(first, "first-reading");
  await summary.getByText(/First spool/).waitFor();
  assert.equal(await use.isEnabled(), true);
  latest = unknown;
  await status.filter({ hasText: "Unknown spool. Select a spool manually." }).waitFor();
  assert.equal(await summary.textContent(), "");
  assert.equal(await use.isDisabled(), true);

  latest = present(first, "first-reading-again");
  await summary.getByText(/First spool/).waitFor();
  refreshIdentity = present(first, "next-reading");
  await use.click();
  await status.filter({ hasText: "Reader identity changed." }).waitFor();
  assert.equal(refreshCount, 1);
  assert.equal(await name.inputValue(), originalName);
  assert.equal(await summary.textContent(), "");
  assert.equal(await use.isDisabled(), true);

  latest = refreshIdentity;
  await summary.getByText(/First spool/).waitFor();
  refreshIdentity = present(replacement, "next-reading");
  await use.click();
  await status.filter({ hasText: "Reader identity changed." }).waitFor();
  assert.equal(refreshCount, 2);
  assert.equal(await name.inputValue(), originalName);
  assert.equal(await summary.textContent(), "");
  assert.equal(await use.isDisabled(), true);

  latest = refreshIdentity;
  await summary.getByText(/Replacement spool/).waitFor();
  await use.click();
  await page.locator("#rfid-dialog").waitFor({ state: "hidden" });
  assert.equal(refreshCount, 3);
  assert.equal(await name.inputValue(), replacement.name);
  assert.equal(await page.getByLabel("Hex color").inputValue(), replacement.palette_values.hex);
  assert.match(await page.locator("#editor-inventory").textContent(), /Spool #8/);
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    for (const workflow of [privateSettings, deskIdentity]) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await workflow(page);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("RFID browser checks passed.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
