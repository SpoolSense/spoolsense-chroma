const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMA_BROWSER_EXECUTABLE });
  try {
    const page = await browser.newPage();
    await page.goto(process.env.CHROMA_BROWSER_URL);
    const response = await page.request.post(`${process.env.CHROMA_BROWSER_URL}/api/swatches`, { data: {
      slicer: "orca", targets: ["#DFDFDF", "#FFFFFF"],
      filaments: [{ name: "Fixture white", manufacturer: "Fixture", material: "PLA", hex: "#FFFFFF" }],
    } });
    assert.equal(response.status(), 200);
    const key = JSON.parse(execFileSync(process.env.CHROMA_TEST_PYTHON || "python3", ["-c",
      "import io,json,sys,zipfile; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); print(z.read('color-key.json').decode())",
    ], { input: await response.body(), encoding: "utf8" }));
    assert.equal(key.tiles.length, 2);
    assert.deepEqual(key.tiles[0].physical_slots, key.tiles[1].physical_slots);
    await page.locator("#advanced-toggle").click();
    await page.getByRole("button", { name: "Print calibration", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Print calibration" });
    await dialog.getByLabel("Import swatch color key").setInputFiles({
      name: "color-key.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(key)),
    });
    await dialog.getByText("2 swatch tiles loaded.").waitFor();
    assert.equal(await dialog.locator(".calibration-tile").count(), 1);
    await dialog.getByText(/Tiles 1, 2 use the same recipe/).waitFor();
    for (const [label, value] of [
      ["Profile name", "Fixture duplicate recipe"], ["Measurement instrument", "Fixture instrument"],
      ["Printer", "Fixture printer"], ["Print process", "Fixture process"],
      ["Nozzle diameter (mm)", "0.4"], ["Layer height (mm)", "0.2"],
      ["Physical spool IDs, one per line in slot order", "fixture-white"],
      ["Default lookup print run", "fixture-run"],
    ]) await dialog.getByLabel(label, { exact: true }).fill(value);
    const reading = dialog.getByRole("group", { name: "Measurement 1" });
    for (const [label, value] of [["L*", "95"], ["a*", "0"], ["b*", "0"]]) {
      await reading.getByLabel(label, { exact: true }).fill(value);
    }
    const [built] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith("/api/calibration/build")),
      dialog.getByRole("button", { name: "Build profile" }).click(),
    ]);
    assert.equal(built.status(), 200);
    const result = await built.json();
    assert.equal(result.profile.samples.length, 1);
    assert.equal(result.evaluation.lookup_recipes, 1);
    console.log("Duplicate recipe calibration browser checks passed.");
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
