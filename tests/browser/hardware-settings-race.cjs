// Run against an isolated private server; device discovery is mocked.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002";
const first = "111111111111111111111111";
const second = "222222222222222222222222";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let delaySettings = false, releaseSettings, settingsStarted;
    const settingsGate = new Promise(resolve => { releaseSettings = resolve; });
    const settingsPending = new Promise(resolve => { settingsStarted = resolve; });
    await page.route("**/api/hardware/settings", async route => {
      if (route.request().method() === "GET" && delaySettings) {
        settingsStarted();
        await settingsGate;
      }
      await route.continue();
    });
    await page.route("**/api/nix/devices", route => route.fulfill({ json: {
      devices: [first, second].map(id => ({ id })), capture: { available: true },
    } }));
    await page.route("**/api/nix/measurements", route => route.fulfill({ json: { measurements: [] } }));
    await page.route("**/api/scanner", route => route.fulfill({ json: {
      available: true, devices: [], simulated: false,
    } }));
    const savedA = { source: "nix", enabled: true, device_id: first };
    await page.request.post(`${url}/api/hardware/settings`, { data: savedA });
    await page.goto(url);
    await page.waitForFunction(() => window.ChromaMeasurements?.measurementSelection()?.source === "nix");
    delaySettings = true;
    await page.locator("#hardware-settings").click();
    await settingsPending;
    await page.locator("#nix-detect").click();
    await page.waitForFunction(() => document.querySelector("#nix-devices").options.length === 2);
    await page.locator("#nix-devices").selectOption(second);
    releaseSettings();
    await page.waitForFunction(() => !document.querySelector("#hardware-measurement-save").disabled);
    assert.equal(await page.locator("#nix-devices").inputValue(), second);
    await page.locator("#hardware-measurement-save").click();
    await page.waitForFunction(() => document.querySelector("#hardware-measurement-status").textContent.includes("enabled. Measure filament"));
    assert.equal((await (await page.request.get(`${url}/api/hardware/settings`)).json()).device_id, second);

    // A later dialog opening must load its new saved device, not the old draft.
    await page.locator("#hardware-close").click();
    await page.request.post(`${url}/api/hardware/settings`, { data: savedA });
    delaySettings = false;
    await page.locator("#hardware-settings").click();
    await page.waitForFunction(() => !document.querySelector("#hardware-measurement-save").disabled);
    await page.locator("#nix-detect").click();
    await page.waitForFunction(() => document.querySelector("#nix-devices").options.length === 2);
    assert.equal(await page.locator("#nix-devices").inputValue(), first);
    assert.deepEqual(errors, []);
    console.log("Delayed settings preserve the current draft; reopening restores the saved device.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
