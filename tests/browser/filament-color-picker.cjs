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
    assert.ok((await page.locator("#filament-color-wheel").getAttribute("aria-valuetext")).includes(original.toUpperCase()));
    await page.locator("#filament-hex").fill("#FFFFFF");
    await page.locator("#lab-l").fill("50");
    await page.locator("#lab-a").fill("12");
    await page.locator("#lab-b").fill("-10");
    await page.locator("#filament-td").fill("3.2");
    const wheel = page.locator("#filament-color-wheel");
    await wheel.scrollIntoViewIfNeeded();
    const bounds = await wheel.boundingBox();
    await wheel.click({ position: { x: bounds.width - 2, y: bounds.height / 2 } });
    const red = await page.locator("#filament-hex").inputValue();
    assert.equal(red.slice(1, 3), "FF");
    assert.ok(parseInt(red.slice(3, 5), 16) < 10 && parseInt(red.slice(5, 7), 16) < 10);
    assert.equal(await page.locator("#lab-l").inputValue(), "");
    assert.equal(await page.locator("#filament-td").inputValue(), "3.2");
    await page.locator("#filament-hex").fill("#998877");
    assert.equal(await page.locator("#filament-brightness").inputValue(), "60");
    assert.ok((await wheel.getAttribute("aria-valuetext")).includes("#998877"));
    await page.locator("#filament-brightness").press("Home");
    assert.equal(await page.locator("#filament-hex").inputValue(), "#000000");
    await page.locator("#filament-brightness").press("End");
    await wheel.click({ position: { x: bounds.width / 2, y: bounds.height / 2 } });
    assert.equal(await page.locator("#filament-hex").inputValue(), "#FFFFFF");
    await wheel.press("ArrowUp");
    assert.notEqual(await page.locator("#filament-hex").inputValue(), "#FFFFFF");
    await page.locator("#filament-eyedropper").click();
    await page.waitForFunction(() => document.querySelector("#filament-hex").value === "#123456");
    assert.ok((await wheel.getAttribute("aria-valuetext")).includes("#123456"));
    await page.locator("#close-dialog").click();
    await page.getByRole("button", { name: /^Edit slot 1,/ }).click();
    assert.equal(await page.locator("#filament-hex").inputValue(), original);
    const fallback = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true });
    await fallback.addInitScript(() => { window.EyeDropper = undefined; });
    await fallback.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8002");
    await fallback.getByRole("button", { name: /^Edit slot 1,/ }).click();
    assert.equal(await fallback.locator("#filament-eyedropper").isVisible(), false);
    assert.equal(await fallback.locator("#filament-color-wheel").isVisible(), true);
    await fallback.locator("#filament-color-wheel").scrollIntoViewIfNeeded();
    const touchWheel = await fallback.locator("#filament-color-wheel").boundingBox();
    const before = await fallback.locator("#filament-hex").inputValue();
    await fallback.touchscreen.tap(touchWheel.x + touchWheel.width / 2, touchWheel.y + touchWheel.height / 2);
    assert.notEqual(await fallback.locator("#filament-hex").inputValue(), before);
    assert.equal(await fallback.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    console.log("Color wheel, brightness, keyboard and touch input, hex sync, screen selection, provenance clearing and fallback passed.");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
