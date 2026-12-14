// Run against an isolated private server. USB responses are simulated.
const assert = require("node:assert/strict");
const path = require("node:path");
const { tmpdir } = require("node:os");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const device = "0123456789abcdef01234567";
    let selection = { enabled: true, source: "nix", device_id: device };
    let connected = true;
    let scans = 0;
    let release;
    let reached;
    const pending = new Promise(resolve => { reached = resolve; });
    const delayed = new Promise(resolve => { release = resolve; });
    const discarded = [];
    const color = { hex: "#009955", lab: [57.123456, -51.123456, 26.123456] };
    const reading = id => ({
      id, ...color, scope: "batch", scope_id: "local-sample:Printed coupon",
      lab_provenance: "measured", source: "nix-mini3-usb-experimental",
      sample_type: "printed_sample", sample_count: 1, stability: "unknown", td_mm: null,
      measured_at: "2026-01-01T12:00:00+00:00", raw_data: { colors: { D65: color } },
    });
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: selection }));
    await page.route("**/api/nix/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/devices")) return route.fulfill({ json: {
        devices: connected ? [{ id: device }] : [], capture: { available: true },
      } });
      if (path.endsWith("/measurements")) return route.fulfill({ json: { measurements: [] } });
      if (path.endsWith("/captures")) {
        scans++;
        assert.deepEqual(route.request().postDataJSON(), { device_id: device, label: "Printed coupon" });
        if (scans === 2) return route.fulfill({ status: 503, json: { detail: "Nix disconnected. Reconnect and retry." } });
        if (scans === 3) { reached(); await delayed; }
        return route.fulfill({ json: { capture_id: String(scans), capture_token: `token-${scans}`, measurement: reading(String(scans)), saved: false } });
      }
      if (path.endsWith("/discard")) {
        const id = path.split("/").at(-2);
        assert.equal(route.request().headers()["x-chroma-nix-token"], `token-${id}`);
        discarded.push(id);
        return route.fulfill({ json: { discarded: true } });
      }
      throw new Error(`Unexpected Nix request: ${path}`);
    });
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    const open = page.getByRole("button", { name: "Take measurement", exact: true });
    const scan = page.locator("#sample-measurement-capture");
    const ready = () => page.waitForFunction(() => !document.querySelector("#sample-measurement-capture").disabled);
    await open.click();
    await ready();
    assert.equal(scans, 0, "Opening must not trigger USB capture");
    assert.equal(await page.locator("#sample-measurement-dialog input").count(), 0);
    const palette = await page.locator("#palette-slots").innerText();
    await scan.click();
    await ready();
    assert.equal(await page.locator("#sample-measurement-hex").innerText(), color.hex);
    assert.match(await page.locator("#sample-measurement-lab").innerText(), /D65.*57.12, -51.12, 26.12/);
    assert.deepEqual(discarded, ["1"]);
    const downloadEvent = page.waitForEvent("download");
    await page.locator("#sample-measurement-download").click();
    const download = await downloadEvent;
    const bundle = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(bundle.measurements[0].lab[0], color.lab[0]);
    assert.equal(JSON.stringify(bundle).includes("token-"), false);
    await page.locator("#sample-measurement-close").click();
    await open.click();
    await ready();
    assert.equal(await page.locator("#sample-measurement-result").isVisible(), true);
    await scan.click();
    await ready();
    assert.match(await page.locator("#sample-measurement-status").innerText(), /disconnected.*previous reading/);
    assert.equal(await page.locator("#sample-measurement-hex").innerText(), color.hex);
    await scan.click();
    await pending;
    assert.equal(await scan.isDisabled(), true);
    await page.keyboard.press("Escape");
    await open.click();
    await ready();
    release();
    await page.waitForResponse(response => response.url().endsWith("/captures/3/discard"));
    assert.deepEqual(discarded, ["1", "3"]);
    // The old request cannot replace the displayed reading after reopening.
    const retainedEvent = page.waitForEvent("download");
    await page.locator("#sample-measurement-download").click();
    const retained = await retainedEvent;
    assert.equal(JSON.parse(await fs.readFile(await retained.path(), "utf8")).measurements[0].id, "1");
    await scan.click();
    await ready();
    assert.equal(scans, 4);
    assert.equal(await page.locator("#palette-slots").innerText(), palette);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.querySelector("#sample-measurement-dialog").scrollWidth <= document.querySelector("#sample-measurement-dialog").clientWidth), true);
    await page.screenshot({ path: path.join(process.env.CHROMA_BROWSER_ARTIFACTS || tmpdir(), "chroma-sample-measurement-mobile.png") });
    await page.locator("#sample-measurement-close").click();
    connected = false;
    await open.click();
    await page.waitForFunction(() => document.querySelector("#sample-measurement-status").textContent.includes("unavailable"));
    assert.equal(await scan.isDisabled(), true);
    await page.locator("#sample-measurement-close").click();
    selection = { ...selection, source: "td1s" };
    await open.click();
    await page.waitForFunction(() => document.querySelector("#sample-measurement-status").textContent.includes("TD1S"));
    assert.equal(await scan.isDisabled(), true);
    await page.locator("#sample-measurement-hardware").click();
    assert.equal(await page.locator("#hardware-dialog").evaluate(d => d.open), true);
    assert.deepEqual(errors, []);
    const publicPage = await browser.newPage();
    await publicPage.route("**/api/config", async route => {
      const response = await route.fetch();
      const config = await response.json();
      await route.fulfill({ json: { ...config, nix_available: false, scanner_available: false } });
    });
    await publicPage.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    await publicPage.waitForFunction(() => document.querySelector("#sample-measurement-open").hidden);
    assert.equal(await publicPage.locator("#sample-measurement-open").isVisible(), false);
    console.log("Standalone coupon capture, no palette writes, download, retry, stale cleanup, hardware selection and mobile checks passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
