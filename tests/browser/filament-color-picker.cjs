const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => {
      window.EyeDropper = class { async open() { return { sRGBHex: "#123456" }; } };
    });
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002");
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    const original = await page.locator("#filament-hex").inputValue();
    assert.equal((await page.locator("#filament-color").inputValue()).toUpperCase(), original.toUpperCase());
    await page.locator("#lab-l").fill("50");
    await page.locator("#lab-a").fill("12");
    await page.locator("#lab-b").fill("-10");
    await page.locator("#filament-td").fill("3.2");
    await page.locator("#filament-color").fill("#abcdef");
    assert.equal(await page.locator("#filament-hex").inputValue(), "#ABCDEF");
    assert.equal(await page.locator("#lab-l").inputValue(), "");
    assert.equal(await page.locator("#filament-td").inputValue(), "3.2");
    await page.locator("#filament-hex").fill("#998877");
    assert.equal(await page.locator("#filament-color").inputValue(), "#998877");
    await page.locator("#filament-eyedropper").click();
    await page.waitForFunction(() => document.querySelector("#filament-hex").value === "#123456");
    assert.equal(await page.locator("#filament-color").inputValue(), "#123456");
    await page.locator("#close-dialog").click();
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    assert.equal(await page.locator("#filament-hex").inputValue(), original);
    const fallback = await browser.newPage();
    await fallback.addInitScript(() => { window.EyeDropper = undefined; });
    await fallback.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002");
    await fallback.getByRole("button", { name: /^Edit slot 1,/ }).click();
    assert.equal(await fallback.locator("#filament-eyedropper").isVisible(), false);
    assert.equal(await fallback.locator("#filament-color").isVisible(), true);
    console.log("Color picker, hex sync, screen selection, provenance clearing and fallback passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
