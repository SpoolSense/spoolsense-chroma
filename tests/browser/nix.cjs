// Start a private local server and run `node tests/browser/nix.cjs` with Playwright installed.
// Set CHROMA_BROWSER_URL, CHROMA_BROWSER_EXECUTABLE or NODE_PATH as needed.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const url = process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8000";
const endpoint = "**/api/nix/devices";
const candidate = { id: "0123456789abcdef01234567", status: "candidate", transport: "usb" };

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage();
    // Let the response reach the page even after cancellation to test the stale-response guard.
    await page.addInitScript(() => {
      const fetch = window.fetch;
      window.fetch = async (path, options) => {
        if (path !== "/api/nix/devices") return fetch(path, options);
        const response = await fetch(path, { ...options, signal: undefined });
        const json = response.json.bind(response);
        response.json = async () => {
          const body = await json();
          window.lastNixPayload = body;
          return body;
        };
        return response;
      };
    });
    let requests = 0;
    let markPending;
    let releasePending;
    const pending = new Promise((resolve) => { markPending = resolve; });
    const release = new Promise((resolve) => { releasePending = resolve; });
    await page.route(endpoint, async (route) => {
      requests += 1;
      if (requests === 3) {
        await route.fulfill({ status: 503, json: { detail: "Install the nix extra" } });
        return;
      }
      const devices = requests === 1 ? [candidate] : [];
      if (requests === 4) {
        devices.push({ ...candidate, id: "stale-candidate" });
        markPending();
        await release;
      }
      await route.fulfill({ json: { transport: "usb", capture: { available: false }, devices } });
    });
    await page.route("**/api/hardware/settings", route => route.fulfill({ json: { source: "nix", enabled: false, device_id: "" } }));
    await page.goto(url);
    const hardware = page.getByRole("button", { name: "Hardware", exact: true });
    const detect = page.getByRole("button", { name: "Detect Nix" });
    const status = page.locator("#nix-status");
    const devices = page.locator("#nix-devices");
    const waitForStatus = (value) => page.waitForFunction(
      (text) => document.querySelector("#nix-status").textContent === text, value,
    );

    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await hardware.click();
    await detect.waitFor();
    assert.equal(requests, 0);
    await detect.click();
    await waitForStatus("Found 1 possible Nix USB device.");
    assert.equal(await devices.inputValue(), candidate.id);
    await detect.click();
    await waitForStatus("No Nix USB candidates found.");
    assert.equal(await devices.isDisabled(), true);
    await detect.click();
    await waitForStatus("Install the nix extra");
    assert.equal(await detect.isEnabled(), true);

    await detect.click();
    await pending;
    assert.equal(await detect.isDisabled(), true);
    await page.keyboard.press("Escape");
    if (!await page.locator("#settings-dialog").evaluate(dialog => dialog.open)) await page.locator("#settings-open").click();
    await hardware.click();
    assert.equal(await status.textContent(), "");
    assert.equal(await detect.isEnabled(), true);
    await detect.click();
    await waitForStatus("No Nix USB candidates found.");
    releasePending();
    await page.waitForFunction(() => window.lastNixPayload?.devices?.[0]?.id === "stale-candidate");
    assert.equal(await status.textContent(), "No Nix USB candidates found.");
    assert.equal(await devices.isDisabled(), true);
    assert.equal(await detect.isEnabled(), true);

    await page.route("**/api/config", async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: { ...await response.json(), public: true, scanner_available: false, nix_available: false },
      });
    });
    await page.reload();
    await page.waitForFunction(() => !document.querySelector("#catalogue-database").disabled);
    assert.equal(await hardware.isVisible(), false);
    assert.equal(await page.locator("#hardware-settings").evaluate(button => button.hidden), true);
    assert.equal(await detect.isVisible(), false);
    assert.equal(requests, 5);
    console.log("Nix USB discovery browser checks passed.");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
