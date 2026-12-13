// Run against a temporary CHROMA_DB with CHROMA_SCANNER_SIMULATED=1.
const assert = require("node:assert/strict");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { chromium } = require("playwright");
const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8013";

(async () => {
  const browser = await chromium.launch({ headless: true, ...(process.env.CHROMA_BROWSER_EXECUTABLE ? { executablePath: process.env.CHROMA_BROWSER_EXECUTABLE } : {}) });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "td1s", enabled: true, device_id: "simulated-td1s" } }));
    await page.goto(url);
    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await page.getByRole("button", { name: "Hardware", exact: true }).click();
    await page.getByRole("button", { name: "Device calibration", exact: true }).click();
    await page.waitForFunction(() => document.querySelector("#device-calibration-device").value === "simulated-td1s" && !document.querySelector("#device-calibration-fields").disabled);
    const name = `Browser fixture ${Date.now()}`;
    await page.locator("#device-calibration-name").fill(name);
    await page.locator("#device-calibration-setup").fill("Fixture firmware and optical setup");
    await page.locator("#device-calibration-source").fill("Independent fixture reference values");
    await page.locator("#device-calibration-td").check();
    const samples = [["#000000", 0], ["#808080", 2], ["#FFFFFF", 4], ["#456789", 3]];
    let index = 0;
    const mock = async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/scanner/captures") {
        assert.equal(route.request().postDataJSON().calibration_id, undefined);
        await route.fulfill({ json: { id: `fixture-${index}`, token: "fixture-token", simulated: true } });
      } else if (path.endsWith("/cancel")) {
        await route.fulfill({ json: { state: "complete" } });
      } else {
        const [hex, td_mm] = samples[index++];
        await route.fulfill({ json: { state: "complete", simulated: true, result: { hex, td_mm, stability: "stable" } } });
      }
    };
    await page.route("**/api/scanner/captures{,/**}", mock);
    for (let i = 0; i < samples.length; i++) {
      const row = page.locator("#device-calibration-samples > fieldset").nth(i);
      await row.locator('[data-key="label"]').fill(`Reference ${i+1}`);
      await row.locator('[data-key="reference_hex"]').fill(samples[i][0]);
      await row.locator('[data-key="reference_td_mm"]').fill(String(samples[i][1]*2));
      await row.getByRole("button", { name: "Capture sample" }).click();
      await page.waitForFunction(([i, color]) => document.querySelectorAll('#device-calibration-samples > fieldset')[i].querySelector('[data-key="observed_hex"]').value === color && !document.querySelector('#device-calibration-fields').disabled, [i, samples[i][0]]);
    }
    await page.unroute("**/api/scanner/captures{,/**}", mock);
    await page.getByRole("button", { name: "Preview correction" }).click();
    await page.waitForFunction(() => !document.querySelector("#device-calibration-save").disabled);
    assert.match(await page.locator("#device-calibration-status").textContent(), /SIMULATION.*Validation did not worsen/);
    assert.equal(await page.locator("#device-calibration-results tbody tr").count(), 4);
    await page.getByRole("button", { name: "Save reviewed profile" }).click();
    await page.waitForFunction(() => document.querySelector("#device-calibration-status").textContent.includes("Profile saved"));
    const profileId = await page.locator("#device-calibration-saved").inputValue();
    assert.match(profileId, /^[a-f0-9]{64}$/);
    await page.screenshot({ path: join(tmpdir(), "chroma-device-calibration-desktop.png") });
    await page.getByRole("button", { name: "Close device calibration" }).click();
    await page.getByRole("button", { name: "Close hardware settings" }).click();
    await page.locator("#settings-close").click();
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    await page.getByRole("button", { name: "Measure filament", exact: true }).click();
    await page.locator("#scanner-spool").fill("Calibration browser fixture");
    await page.waitForFunction((id) => [...document.querySelector("#scanner-calibration").options].some((o) => o.value === id), profileId);
    await page.locator("#scanner-calibration").selectOption(profileId);
    await page.getByRole("button", { name: "Start capture", exact: true }).click();
    assert.match(await page.locator("#scanner-capture-status").textContent(), /Confirm the device setup/);
    await page.locator("#scanner-calibration-confirm").check();
    await page.getByRole("button", { name: "Start capture", exact: true }).click();
    await page.getByRole("button", { name: "Save measurement and use color" }).waitFor();
    assert.equal(await page.locator("#scanner-td").textContent(), "6.84 mm");
    assert.match(await page.locator("#scanner-correction").textContent(), /device reported.*3.42 mm/);
    // A failed correction must allow a new capture without closing the dialog.
    await page.getByRole("button", { name: "Discard and change profile" }).click();
    assert.equal(await page.locator("#scanner-calibration").isEnabled(), true);
    assert.equal(await page.locator("#scanner-calibration").inputValue(), "");
    await page.locator("#scanner-calibration").selectOption(profileId);
    await page.locator("#scanner-calibration-confirm").check();
    const failing = async (route) => {
      const response = await route.fetch();
      const snapshot = await response.json();
      if (snapshot.state === "complete" && snapshot.result) {
        snapshot.result.stability = "unknown";
        snapshot.result.raw_data.calibration_error = "Reading is outside the fitted reference range; capture without this profile";
      }
      await route.fulfill({ response, json: snapshot });
    };
    await page.route("**/api/scanner/captures/*", failing);
    await page.getByRole("button", { name: "Start capture", exact: true }).click();
    await page.waitForFunction(() => document.querySelector("#scanner-correction").textContent.includes("Correction unavailable"));
    assert.equal(await page.getByRole("button", { name: "Save measurement and use color" }).isVisible(), false);
    await page.unroute("**/api/scanner/captures/*", failing);
    await page.getByRole("button", { name: "Discard and change profile" }).click();
    assert.equal(await page.locator("#scanner-calibration-confirm").isChecked(), false);
    const nextRequest = page.waitForRequest(r => r.method() === "POST" && r.url().endsWith("/api/scanner/captures"));
    await page.getByRole("button", { name: "Start capture", exact: true }).click();
    assert.equal((await nextRequest).postDataJSON().calibration_id, undefined);
    await page.getByRole("button", { name: "Save measurement and use color" }).waitFor();
    assert.equal(await page.locator("#scanner-td").textContent(), "3.42 mm");
    await page.getByRole("button", { name: "Discard and change profile" }).click();
    await page.locator("#scanner-calibration").selectOption(profileId);
    await page.locator("#scanner-calibration-confirm").check();
    await page.getByRole("button", { name: "Start capture", exact: true }).click();
    await page.getByRole("button", { name: "Save measurement and use color" }).waitFor();
    assert.equal(await page.locator("#scanner-td").textContent(), "6.84 mm");
    await page.getByRole("button", { name: "Save measurement and use color" }).click();
    await page.waitForFunction(() => !document.querySelector("#scanner-dialog").open);
    await page.reload();
    await page.setViewportSize({ width: 390, height: 844 });
    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await page.getByRole("button", { name: "Hardware", exact: true }).click();
    await page.getByRole("button", { name: "Device calibration", exact: true }).click();
    await page.waitForFunction((id) => [...document.querySelector("#device-calibration-saved").options].some((o) => o.value === id), profileId);
    await page.screenshot({ path: join(tmpdir(), "chroma-device-calibration-mobile.png") });
    assert.deepEqual(errors, []);
    console.log("PASS: reference capture, preview, explicit save, device-profile confirmation, corrected measurement approval, retained original values, profile reload, desktop/mobile page rendering.");
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
