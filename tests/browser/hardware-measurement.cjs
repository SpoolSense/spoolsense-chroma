// Run against an isolated private server. Nix USB is mocked; settings use the API.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002";
const first = "111111111111111111111111";
const selected = "222222222222222222222222";
const lab = [57.123456, -51.123456, 26.123456];

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let devices = [first, selected];
    let td1sDevices;
    let scans = 0, saves = 0;
    const discarded = [];
    let holdCapture, startedCapture;
    let releaseDiscovery;
    const discoveryGate = new Promise(resolve => { releaseDiscovery = resolve; });
    await page.route("**/api/scanner", async route => {
      await discoveryGate;
      if (td1sDevices) return route.fulfill({ json: { available: true, devices: td1sDevices, simulated: true } });
      await route.continue();
    });
    const reading = id => ({ id: String(id), scope: "spool", scope_id: "local:Example spool",
      hex: "#009955", lab, lab_provenance: "measured", td_mm: null,
      source: "nix-mini3-usb-experimental", sample_type: "printed_sample",
      measured_at: "2026-01-01T12:00:00+00:00", stability: "unknown", sample_count: 1,
      raw_data: { colors: { D50: { hex: "#009954", lab: [58, -50, 25] } } } });
    await page.route("**/api/nix/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/devices")) return route.fulfill({ json: {
        devices: devices.map(id => ({ id })), capture: { available: true },
      } });
      if (path.endsWith("/measurements")) return route.fulfill({ json: { measurements: [] } });
      if (path.endsWith("/captures")) {
        const id = ++scans;
        assert.deepEqual(route.request().postDataJSON(), {
          device_id: selected, label: "Example spool", spool_label: "Example spool",
        });
        startedCapture?.();
        if (holdCapture) await holdCapture;
        return route.fulfill({ json: { capture_id: String(id), capture_token: `token-${id}`, measurement: reading(id), saved: false } });
      }
      const id = path.split("/").at(-2);
      assert.equal(route.request().headers()["x-chroma-nix-token"], `token-${id}`);
      if (path.endsWith("/discard")) {
        discarded.push(id);
        return route.fulfill({ json: { discarded: true } });
      }
      if (path.endsWith("/save")) {
        if (++saves === 1) return route.fulfill({ status: 503, json: { detail: "Save failed. Retry this reading." } });
        return route.fulfill({ json: { measurement: reading(id), saved: true } });
      }
      throw new Error(`Unexpected endpoint: ${path}`);
    });
    await page.request.post(`${url}/api/hardware/settings`, { data: { source: "nix", enabled: false, device_id: first } });
    await page.goto(url);
    const slot = () => page.getByRole("button", { name: /^Edit slot 1,/ });
    await slot().click();
    await page.locator("#measurement-device-hint").waitFor();
    assert.equal(await page.locator("#measure-filament").isVisible(), false);
    await page.locator("#close-dialog").click();
    if (!await page.locator("#settings-dialog").isVisible()) await page.locator("#settings-open").click();
    await page.locator("#hardware-settings").click();
    await page.locator("#hardware-measurement-source").selectOption("nix");
    await page.locator("#hardware-measurement-save").click();
    await page.waitForFunction(() => document.querySelector("#hardware-measurement-status").textContent.includes("Detect and select"));
    assert.equal((await (await page.request.get(`${url}/api/hardware/settings`)).json()).enabled, false);
    assert.equal(await page.locator("#hardware-td1s").isVisible(), false);
    await page.locator("#nix-detect").click();
    await page.waitForFunction(() => document.querySelector("#nix-devices").options.length === 2);
    await page.locator("#nix-devices").selectOption(selected);
    releaseDiscovery();
    await page.waitForFunction(() => document.querySelector("#hardware-status").textContent.includes("detected"));
    assert.equal(await page.locator("#nix-devices").inputValue(), selected);
    await page.locator("#nix-detect").click();
    await page.waitForFunction(() => !document.querySelector("#nix-detect").disabled);
    assert.equal(await page.locator("#nix-devices").inputValue(), selected);
    await page.locator("#hardware-measurement-save").click();
    await page.waitForFunction(() => document.querySelector("#hardware-measurement-status").textContent.includes("enabled. Measure filament"));
    await page.locator("#hardware-close").click();
    await page.locator("#settings-close").click();
    await page.reload();
    await slot().click();
    await page.locator("#filament-name").fill("Example spool");
    await page.locator("#filament-td").fill("3.8");
    await page.locator("#measure-filament").click();
    assert.equal(await page.locator("#scanner-dialog").isVisible(), false);
    await page.locator("#nix-filament-capture").click();
    await page.locator("#nix-filament-result").waitFor();
    assert.equal(scans, 1);
    assert.equal(saves, 0);
    await page.locator("#nix-filament-save").click();
    await page.waitForFunction(() => document.querySelector("#nix-filament-status").textContent.includes("Save failed"));
    assert.equal(await page.locator("#nix-filament-dialog").isVisible(), true);
    await page.locator("#nix-filament-save").click();
    await page.locator("#nix-filament-dialog").waitFor({ state: "hidden" });
    assert.equal(await page.locator("#filament-hex").inputValue(), "#009955");
    assert.deepEqual(await page.locator("#lab-l, #lab-a, #lab-b").evaluateAll(nodes => nodes.map(n => Number(n.value))), lab);
    assert.equal(await page.locator("#filament-td").inputValue(), "3.8");
    assert.match(await page.locator("#editor-color-source").textContent(), /Nix printed-sample/);
    assert.doesNotMatch(await slot().textContent(), /Nix printed-sample/);
    const solve = page.waitForRequest(r => r.url().endsWith("/api/solve"));
    await page.locator("#apply-filament").click();
    const filament = (await solve).postDataJSON().filaments[0];
    assert.deepEqual(filament.lab, lab);
    assert.equal(filament.td_mm, 3.8);
    await slot().click();
    devices = [first];
    await page.locator("#measure-filament").click();
    await page.waitForFunction(() => document.querySelector("#nix-filament-status").textContent.includes("unavailable"));
    assert.equal(await page.locator("#nix-filament-capture").isDisabled(), true);
    assert.equal(scans, 1);
    await page.locator("#nix-filament-close").click();
    devices = [first, selected];
    await page.locator("#measure-filament").click();
    let release;
    holdCapture = new Promise(resolve => { release = resolve; });
    const pending = new Promise(resolve => { startedCapture = resolve; });
    await page.locator("#nix-filament-capture").click();
    await pending;
    await page.locator("#nix-filament-close").click();
    await page.locator("#close-dialog").click();
    await page.getByRole("button", { name: /^Edit slot 2,/ }).click();
    const untouched = await page.locator("#filament-hex").inputValue();
    release();
    await page.waitForResponse(r => r.url().endsWith("/captures/2/discard"));
    assert.ok(discarded.includes("2"));
    assert.equal(await page.locator("#filament-hex").inputValue(), untouched);
    await page.locator("#close-dialog").click();
    if (!await page.locator("#settings-dialog").isVisible()) await page.locator("#settings-open").click();
    await page.locator("#hardware-settings").click();
    await page.locator("#hardware-measurement-source").selectOption("td1s");
    await page.locator("#hardware-measurement-disable").click();
    await page.waitForFunction(() => document.querySelector("#hardware-measurement-status").textContent.includes("disabled"));
    assert.deepEqual(await (await page.request.get(`${url}/api/hardware/settings`)).json(),
      { source: "nix", enabled: false, device_id: selected });
    await page.locator("#hardware-close").click();
    await page.locator("#settings-close").click();
    await page.reload();
    await slot().click();
    assert.equal(await page.locator("#measure-filament").isVisible(), false);
    await page.locator("#close-dialog").click();
    if (!await page.locator("#settings-dialog").isVisible()) await page.locator("#settings-open").click();
    await page.locator("#hardware-settings").click();
    await page.locator("#hardware-measurement-source").selectOption("td1s");
    await page.locator("#hardware-device").selectOption("simulated-td1s");
    await page.locator("#hardware-measurement-save").click();
    await page.waitForFunction(() => document.querySelector("#hardware-measurement-status").textContent.startsWith("TD1S enabled."));
    await page.locator("#hardware-close").click();
    await page.locator("#settings-close").click();
    const alternateTd1s = { id: "other-connected-td1s", label: "Other connected TD1S" };
    td1sDevices = [alternateTd1s, { id: "simulated-td1s", label: "Selected TD1S" }];
    await slot().click();
    await page.locator("#measure-filament").click();
    await page.locator("#scanner-dialog").waitFor();
    await page.waitForFunction(() => document.querySelector("#scanner-device").value === "simulated-td1s");
    assert.equal(await page.locator("#nix-filament-dialog").isVisible(), false);
    const scannerDevice = page.locator("#scanner-device");
    assert.equal(await scannerDevice.isDisabled(), true);
    assert.equal(await scannerDevice.locator(`option[value="${alternateTd1s.id}"]`).count(), 0);
    await page.locator("#scanner-spool").fill("TD1S fixture spool");
    assert.equal(await page.locator("#scanner-start").isEnabled(), true);
    const submittedDevice = await page.locator("#scanner-form").evaluate((form, alternate) => {
      const device = form.querySelector("#scanner-device");
      const selectedId = device.value;
      const option = new Option(alternate.label, alternate.id);
      device.add(option);
      device.value = alternate.id;
      const fetch = window.fetch;
      let submittedId = null;
      window.fetch = (path, options) => {
        if (path !== "/api/scanner/captures") return fetch(path, options);
        submittedId = JSON.parse(options.body).device_id;
        return Promise.reject(new Error("Intercepted test capture"));
      };
      try {
        form.dispatchEvent(new Event("submit", { cancelable: true }));
        return submittedId;
      } finally {
        window.fetch = fetch;
        device.value = selectedId;
        option.remove();
      }
    }, alternateTd1s);
    assert.equal(submittedDevice, null);
    await page.request.post(`${url}/api/hardware/settings`, { data: { source: "td1s", enabled: true, device_id: "disconnected-td1s" } });
    await page.reload();
    await slot().click();
    await page.locator("#measure-filament").click();
    await page.waitForFunction(() => document.querySelector("#scanner-status").textContent.includes("Selected TD1S is unavailable"));
    assert.equal(await scannerDevice.inputValue(), "");
    assert.equal(await scannerDevice.isDisabled(), true);
    assert.equal(await scannerDevice.locator("option").count(), 1);
    await page.locator("#scanner-spool").fill("TD1S fixture spool");
    assert.equal(await page.locator("#scanner-start").isDisabled(), true);
    assert.deepEqual(errors, []);
    console.log("Hardware selection, Nix capture, retry, TD preservation, stale capture and TD1S routing passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
