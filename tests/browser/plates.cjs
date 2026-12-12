// Run against an isolated Chroma server with the repository's Python environment.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { resolve } = require("node:path");
const { chromium } = require("playwright");

async function main() {
  const root = resolve(__dirname, "../..");
  const fixture = execFileSync(process.env.CHROMA_TEST_PYTHON || resolve(root, ".venv/bin/python"), [
    "-c", "import sys; sys.path.insert(0, 'tests'); from test_plates import multi_plate; sys.stdout.buffer.write(multi_plate())",
  ], { cwd: root, stdio: ["ignore", "pipe", "ignore"] });
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() => {
      window.testExports = [];
      const original = window.fetch;
      window.fetch = function(url, options) {
        if (url === "/api/convert") window.testExports.push(JSON.parse(options.body.get("settings")));
        return original.apply(this, arguments);
      };
    });
    await page.goto(process.env.CHROMA_BROWSER_URL || "http://127.0.0.1:8003");
    await page.locator("#recipes tr").first().waitFor();
    await page.locator("#file").setInputFiles({ name: "three-plates.3mf", mimeType: "model/3mf", buffer: fixture });
    await page.locator("#plate-dialog").waitFor();
    assert.equal(await page.locator("#plate-choice option").count(), 3);
    await page.locator("#plate-choice").selectOption("2");
    await page.locator("#plate-load").click();
    await page.waitForFunction(() => document.getElementById("model-label").textContent.includes("Test 2"));
    await page.waitForFunction(() => !document.getElementById("convert").disabled);
    const [download] = await Promise.all([page.waitForEvent("download"), page.locator("#convert").click()]);
    assert.match(download.suggestedFilename(), /plate-2-ss_chroma\.3mf$/);
    assert.equal(await page.evaluate(() => window.testExports[0].plate), 2);
    await download.delete();
    await page.locator("#change-plate").click();
    await page.locator("#plate-dialog").waitFor();
    await page.locator("#plate-cancel").click();
    assert.match(await page.locator("#model-label").textContent(), /Test 2/);
    await page.locator("#change-plate").click();
    await page.locator("#plate-choice").selectOption("1");
    await page.locator("#plate-load").click();
    await page.waitForFunction(() => document.getElementById("model-label").textContent.includes("Test 1"));
    await page.waitForFunction(() => !document.getElementById("convert").disabled);
    const [second] = await Promise.all([page.waitForEvent("download"), page.locator("#convert").click()]);
    assert.match(second.suggestedFilename(), /plate-1-ss_chroma\.3mf$/);
    assert.equal(await page.evaluate(() => window.testExports[1].plate), 1);
    await second.delete();
    assert.deepEqual(errors, []);
    console.log("Plate selection, cancellation, switching and export passed.");
  } finally {
    await browser.close();
  }
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
