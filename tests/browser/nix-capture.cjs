// Run against a private local server with Playwright installed. USB is mocked.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const saved = [];
    const discarded = [];
    let scans = 0;
    let saves = 0;
    let holdSave;
    let holdDiscard;
    let release;
    let markPending;
    const pending = new Promise(resolve => { markPending = resolve; });
    const late = new Promise(resolve => { release = resolve; });
    const reading = id => ({
      id, scope: "batch", scope_id: "local-sample:Green test", hex: "#009955",
      lab: [57.123456, -51.123456, 26.123456], lab_provenance: "measured",
      source: "nix-mini3-usb-experimental", device: "Nix Mini 3",
      sample_type: "printed_sample", sample_count: 1, stability: "unknown", td_mm: null,
      measured_at: "2026-01-01T12:00:00+00:00",
      raw_data: { sample_label: "Green test", firmware: "F0.0.0", colors: {
        D65: { hex: "#009955", lab: [57.123456, -51.123456, 26.123456] },
        D50: { hex: "#009954", lab: [57.987654, -50.987654, 25.987654] },
      } },
    });
    await page.route("**/api/nix/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/devices")) return route.fulfill({ json: {
        devices: [{ id: "0123456789abcdef01234567" }], capture: { available: true },
      } });
      if (path.endsWith("/measurements")) return route.fulfill({ json: { schema_version: 1, measurements: saved } });
      if (path.endsWith("/captures")) {
        scans++;
        assert.deepEqual(route.request().postDataJSON(), { device_id: "0123456789abcdef01234567", label: "Nix hardware test" });
        if (scans === 2) { markPending(); await late; }
        return route.fulfill({ json: { capture_id: String(scans), capture_token: `token-${scans}`, measurement: reading(String(scans)), saved: false } });
      }
      const id = path.split("/").at(-2);
      assert.equal(route.request().headers()["x-chroma-nix-token"], `token-${id}`);
      if (path.endsWith("/discard")) {
        if (holdDiscard) await holdDiscard;
        discarded.push(id);
        return route.fulfill({ json: { discarded: true } });
      }
      if (path.endsWith("/save")) {
        saves++;
        if (holdSave) await holdSave;
        if (saves === 1) return route.fulfill({ status: 503, json: { detail: "Save failed. Retry this reading." } });
        saved.push(reading(id));
        return route.fulfill({ json: { measurement: reading(id), saved: true } });
      }
      throw new Error(`Unexpected Nix request: ${path}`);
    });
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "nix", enabled: false, device_id: "" } }));
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000");
    const hardware = page.getByRole("button", { name: "Hardware", exact: true });
    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await hardware.click();
    await page.locator("#nix-detect").click();
    assert.equal(await page.locator("#nix-label").count(), 0);
    await page.waitForFunction(() => !document.querySelector("#nix-capture").disabled);
    assert.equal(scans, 0);
    await page.locator("#nix-capture").click();
    await page.locator("#nix-result").waitFor();
    assert.equal(saves, 0);
    assert.match(await page.locator("#nix-lab").textContent(), /D65.*57.12/);
    await page.locator("#nix-reference").selectOption("D50");
    assert.match(await page.locator("#nix-lab").textContent(), /D50.*57.99/);
    const downloadEvent = page.waitForEvent("download");
    await page.locator("#nix-download").click();
    const download = await downloadEvent;
    const bundle = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(bundle.measurements[0].lab[0], 57.123456);
    assert.equal(bundle.measurements[0].raw_data.colors.D50.lab[0], 57.987654);
    assert.equal(JSON.stringify(bundle).includes("token-"), false);
    let releaseSave;
    holdSave = new Promise(resolve => { releaseSave = resolve; });
    const saving = page.waitForRequest(request => request.url().endsWith("/captures/1/save"));
    await page.locator("#nix-save").click();
    await saving;
    assert.equal(await page.locator("#hardware-close").isDisabled(), true);
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("#hardware-dialog").evaluate(d => d.open), true);
    assert.deepEqual(discarded, []);
    releaseSave();
    holdSave = undefined;
    await page.waitForFunction(() => document.querySelector("#nix-capture-status").textContent.includes("Save failed"));
    assert.equal(await page.locator("#hardware-close").isEnabled(), true);
    assert.equal(await page.locator("#nix-save").isEnabled(), true);
    await page.locator("#nix-save").click();
    await page.waitForFunction(() => document.querySelector("#nix-details").textContent.includes("Saved locally"));
    assert.equal(saved.length, 1);
    assert.equal(await page.locator("#nix-save").isDisabled(), true);
    await page.locator("#nix-discard").click();
    await page.getByText("Saved Nix measurements", { exact: true }).click();
    await page.locator("#nix-history").selectOption("0");
    assert.equal(await page.locator("#nix-result").isVisible(), true);
    assert.equal(await page.locator("#nix-save").isDisabled(), true);
    await page.locator("#nix-capture").click();
    await pending;
    await page.keyboard.press("Escape");
    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await hardware.click();
    release();
    await page.waitForResponse(response => response.url().endsWith("/captures/2/discard"));
    assert.equal(await page.locator("#nix-result").isVisible(), false);
    assert.deepEqual(discarded.sort(), ["1", "2"]);
    assert.equal(saved.length, 1);
    // Imported ledger records can lack optional raw device metadata.
    saved.push({ ...reading("imported"), raw_data: null });
    await page.locator("#nix-history-refresh").click();
    await page.waitForFunction(() => document.querySelector("#nix-history").options.length === 3);
    await page.locator("#nix-history").selectOption("1");
    assert.match(await page.locator("#nix-lab").textContent(), /unavailable/);
    await page.locator("#nix-reference").selectOption("D65");
    assert.match(await page.locator("#nix-lab").textContent(), /57.12/);
    // Rescanning waits for cleanup before using the Pi's single request slot.
    await page.locator("#nix-detect").click();
    await page.waitForFunction(() => !document.querySelector("#nix-capture").disabled);
    await page.locator("#nix-capture").click();
    await page.waitForFunction(() => !document.querySelector("#nix-save").disabled);
    for (const closeDuringCleanup of [false, true]) {
      const before = scans;
      let releaseDiscard;
      holdDiscard = new Promise(resolve => { releaseDiscard = resolve; });
      const cleanup = page.waitForRequest(request => request.url().endsWith(`/captures/${before}/discard`));
      await page.locator("#nix-capture").click();
      await cleanup;
      assert.equal(await page.locator("#nix-capture").isDisabled(), true);
      assert.equal(scans, before);
      if (closeDuringCleanup) await page.keyboard.press("Escape");
      const cleaned = page.waitForResponse(response => response.url().endsWith(`/captures/${before}/discard`));
      releaseDiscard();
      holdDiscard = undefined;
      await cleaned;
      if (closeDuringCleanup) {
        if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
        await hardware.click();
        assert.equal(scans, before);
      } else {
        await page.waitForFunction(() => !document.querySelector("#nix-save").disabled);
        assert.equal(scans, before + 1);
      }
    }
    assert.deepEqual(errors, []);
    console.log("Nix capture, review, save retry, download and stale-response browser checks passed.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
