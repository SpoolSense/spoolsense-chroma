"use strict";

const byId = (id) => document.getElementById(id);
const examplePalette = [
  { slot: 1, name: "Cyan", hex: "#009BAF" },
  { slot: 2, name: "Yellow", hex: "#F4CC36" },
  { slot: 3, name: "Magenta", hex: "#DF4684" },
  { slot: 4, optional: "black", name: "Black", hex: "#242628" },
  { slot: 5, name: "White", hex: "#F4F3E9" },
].map((filament) => ({ ...filament, material: "PLA", manufacturer: "", synthetic: true }));
const extraFilamentSuggestions = [
  { name: "Warm red", hex: "#C83229" },
  { name: "Deep blue", hex: "#264A9B" },
];

let palette = [...examplePalette];
let maxFilaments;
let scene;
let modelName = "";
let modelFile;
let activeExport;
let conversionTargets = {};
const defaultSwatchCount = 12;
const maxSwatchCount = 36;
let selectedSwatches = new Set();
let solution;
let loadingModel = false;
let modelRequest = 0;
let solveRequest = 0;
let editSlot;
let catalogueRequest = 0;
let catalogueTimer;
let catalogueStatusRequest = 0;
let cataloguePoll;
let catalogueOffset = 0;
let editorColor;

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function swatch(hex, tag = "span") {
  const node = element(tag, "swatch");
  if (/^#[0-9a-f]{6}$/i.test(hex)) node.style.backgroundColor = hex;
  node.setAttribute("aria-hidden", "true");
  return node;
}

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(await responseError(response));
  return response.json();
}

async function responseError(response) {
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!contentType.includes("json")) {
    if (contentType.includes("text/plain")) return (await response.text()) || `Request failed (${response.status}).`;
    return `Request failed (${response.status}).`;
  }
  const body = await response.json();
  if (typeof body.detail === "string") return body.detail;
  if (typeof body.error === "string") return body.error;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  return `Request failed (${response.status}).`;
}

function postJSON(path, body) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function setStatus(message, isError = false) {
  const status = byId("status");
  status.textContent = message;
  status.classList.toggle("error", isError);
}

function showMessage(id, message) {
  const node = byId(id);
  node.textContent = message;
  node.hidden = !message;
}

function colorSource(filament) {
  return filament.synthetic ? "Synthetic example" : filament.source || "Custom color";
}

function renderPalette() {
  const list = byId("palette-slots");
  list.replaceChildren();
  for (const filament of palette) {
    const button = element("button", "slot");
    button.type = "button";
    button.setAttribute("aria-label", `Edit slot ${filament.slot}, ${filament.name}`);
    const text = element("span");
    const details = [filament.manufacturer, filament.material, filament.lab && filament.lab_provenance !== "derived" ? "Measured CIELAB" : "Hex estimate", colorSource(filament)];
    const description = element("span", "slot-detail", details.filter(Boolean).join(" · "));
    description.id = `slot-${filament.slot}-details`;
    button.setAttribute("aria-describedby", description.id);
    text.append(element("span", "slot-name", filament.name), description);
    button.append(element("span", "slot-number", String(filament.slot).padStart(2, "0")), swatch(filament.hex), text, element("span", "chevron", "›"));
    button.addEventListener("click", () => openEditor(filament.slot));
    list.append(button);
  }
  const materialCount = new Set(palette.map(({ material }) => material.trim().toLowerCase())).size;
  byId("material-warning").textContent = materialCount > 1 ? "Warning: mixed material types. Use matching materials for a print." : "";
  byId("palette-summary").textContent = palette.some(({ synthetic }) => synthetic) ? "Includes synthetic examples. Edit a slot to choose a catalogue color." : "Loaded filament colors";
  updatePaletteCapacity();
}

function updatePaletteCapacity() {
  byId("capacity").textContent = maxFilaments === undefined ? String(palette.length) : `${palette.length} / ${maxFilaments}`;
  const paletteFull = maxFilaments !== undefined && palette.length >= maxFilaments;
  byId("add-slot").disabled = paletteFull;
  const restoreBlack = byId("restore-black");
  restoreBlack.hidden = palette.some(({ optional }) => optional === "black");
  restoreBlack.disabled = paletteFull;
}

function renderWarnings() {
  const warnings = [...new Set([...(scene?.warnings ?? []), ...(solution?.warnings ?? [])])];
  const node = byId("warning-list");
  if (warnings.length) {
    const list = element("ul");
    list.append(...warnings.map((warning) => element("li", "", warning)));
    node.replaceChildren(element("h3", "", "Warnings"), list);
  } else {
    node.replaceChildren();
  }
}

function hexCell(hex, forTarget = false, tile) {
  const content = element("span", "swatch-cell");
  const tileLabel = tile && `${tile.number}. ${tile.name}`;
  if (forTarget) {
    const checkbox = element("input", "swatch-select");
    checkbox.type = "checkbox";
    checkbox.checked = selectedSwatches.has(hex);
    const targetLabel = tileLabel ? `${tileLabel} (${hex})` : hex;
    checkbox.setAttribute("aria-label", `Test swatch for ${targetLabel}`);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selectedSwatches.add(hex);
      else selectedSwatches.delete(hex);
      updateExportControls();
    });
    content.append(checkbox);
  }
  const hexLabel = element("span", "hex", hex);
  const label = tileLabel ? element("span") : hexLabel;
  if (tileLabel) label.append(element("span", "tile-name", tileLabel), hexLabel);
  content.append(swatch(hex), label);
  const cell = element(forTarget ? "th" : "td");
  if (forTarget) cell.scope = "row";
  cell.append(content);
  return cell;
}

function renderRecipes() {
  const rows = byId("recipes");
  rows.replaceChildren();
  byId("download").disabled = !solution?.recipes.length || loadingModel;
  renderWarnings();

  if (!solution) {
    updateExportControls();
    return;
  }
  let poorMatches = 0;
  const tiles = new Map(scene.reference_test?.tiles.map((tile) => [tile.hex, tile]));
  solution.recipes.forEach((recipe, index) => {
    const row = element("tr");
    const { hex } = scene.targets[index];
    const targetCell = hexCell(hex, true, tiles.get(hex));
    const predictedCell = hexCell(recipe.predicted_hex);
    const mixCell = element("td");
    const mix = element("div", "recipe-mix");
    recipe.indices.forEach((filamentIndex, mixIndex) => {
      const filament = palette[filamentIndex];
      const ratio = Math.round(recipe.ratios[mixIndex] * 100);
      const label = element("span", "recipe-label");
      label.title = filament.name;
      label.append(swatch(filament.hex, "i"), document.createTextNode(`Slot ${filament.slot} · ${ratio}%`));
      mix.append(label);
    });
    mixCell.append(mix);
    const metricCell = element("td");
    const metric = element("span", recipe.out_of_gamut ? "metric caution" : "metric", Number(recipe.delta_e).toFixed(1));
    metricCell.append(metric);
    if (recipe.out_of_gamut) {
      poorMatches += 1;
      metricCell.append(element("span", "match-label", "Poor predicted match"));
    }
    row.append(targetCell, predictedCell, mixCell, metricCell);
    rows.append(row);
  });
  const count = solution.recipes.length;
  const caution = poorMatches ? ` · ${poorMatches} poor predicted ${poorMatches === 1 ? "match" : "matches"}` : "";
  byId("results-summary").textContent = `${count} ${count === 1 ? "target" : "targets"} · 10% mixing steps${caution}`;
  updateExportControls();
}

function solveSettings() {
  return {
    targets: scene.targets.map(({ hex }) => hex),
    filaments: palette.map(({ name, manufacturer, hex, material, lab, lab_provenance, td_mm }) => ({
      name, manufacturer: manufacturer || "Unspecified", hex, material, lab, lab_provenance, td_mm,
    })),
    step_percent: 10,
    max_components: 3,
  };
}

async function solve() {
  const currentRequest = ++solveRequest;
  solution = undefined;
  const usableTargets = scene?.targets.length;
  byId("results-summary").textContent = usableTargets ? "Calculating with the loaded palette…" : "No target colors to mix";
  renderRecipes();
  predictionRenderer?.setColors(null);
  showMessage("prediction-message", usableTargets ? "Calculating recipes…" : "No target colors to mix");
  if (!usableTargets) return;
  try {
    const result = await postJSON("/api/solve", solveSettings());
    if (currentRequest !== solveRequest) return;
    solution = result;
    renderRecipes();
    const colors = new Map(scene.targets.map(({ hex }, index) => [hex, solution.recipes[index].predicted_hex]));
    predictionRenderer?.setColors(colors);
    showMessage("prediction-message", predictionRenderer ? "" : "WebGL is unavailable in this browser");
  } catch (error) {
    if (currentRequest !== solveRequest) return;
    byId("results-summary").textContent = error.message;
    showMessage("prediction-message", "Color preview unavailable");
  }
}

function updatePalette(next) {
  palette = next.map((filament, index) => ({ ...filament, slot: index + 1 }));
  renderPalette();
  if (scene && !loadingModel) solve();
}

async function loadModel(file) {
  if (file && !file.name.toLowerCase().endsWith(".3mf")) {
    setStatus("Choose a file with the .3mf extension.", true);
    return;
  }
  const maxUpload = Number(byId("file").dataset.maxBytes);
  if (file && Number.isFinite(maxUpload) && file.size > maxUpload) {
    setStatus(`Choose a 3MF smaller than ${maxUpload / (1024 * 1024)} MiB.`, true);
    return;
  }
  const currentRequest = ++modelRequest;
  ++solveRequest;
  loadingModel = true;
  renderRecipes();
  setStatus(file ? "Reading 3MF…" : "Loading the color test…");
  try {
    const result = file
      ? await request("/api/preview", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file })
      : await request("/api/demo");
    if (currentRequest !== modelRequest) return;
    const geometry = buildGeometry(result.meshes);
    scene = result;
    const reference = scene.reference_test;
    selectedSwatches = new Set(scene.targets.slice(0, reference ? maxSwatchCount : defaultSwatchCount).map(({ hex }) => hex));
    modelFile = file;
    modelName = file?.name ?? reference?.title ?? result.name ?? "Color test";
    byId("model-label").textContent = file ? modelName : `${modelName} · Built-in 3MF`;
    byId("reference-note").hidden = !reference;
    const triangleCount = scene.meshes.reduce((total, mesh) => total + mesh.triangles.length, 0);
    const modelHeight = reference ? `${reference.height_mm} mm high · ` : "";
    byId("model-metrics").textContent = `${modelHeight}${triangleCount.toLocaleString()} triangles`;
    originalRenderer?.setGeometry(geometry);
    predictionRenderer?.setGeometry(geometry);
    resetCamera();
    showMessage("viewer-message", originalRenderer ? "" : "WebGL is unavailable in this browser");
    setStatus("");
  } catch (error) {
    if (currentRequest !== modelRequest) return;
    setStatus(error.message, true);
    if (!scene) {
      byId("model-label").textContent = "Open a 3MF to get started";
      showMessage("viewer-message", "Drop a 3MF here or use Open 3MF");
    }
  } finally {
    if (currentRequest === modelRequest) {
      loadingModel = false;
      solve();
    }
  }
}

const editor = byId("edit-dialog");
const form = byId("filament-form");
const catalogueDatabase = byId("catalogue-database");
const searchInput = byId("catalogue-search");
const brandInput = byId("catalogue-brand");
const typeInput = byId("catalogue-type");
const catalogueResults = byId("catalogue-results");
const catalogueMore = byId("catalogue-more");
const catalogueSync = byId("catalogue-sync");
const catalogueSource = byId("catalogue-source");
const hexInput = byId("filament-hex");
const labInputs = [byId("lab-l"), byId("lab-a"), byId("lab-b")];
const applyButton = byId("apply-filament");
const cataloguePreference = "chroma.catalogue-source";
let catalogues = {};

function updateCatalogueCredit() {
  const source = catalogues[catalogueDatabase.value];
  const link = byId("catalogue-credit-link");
  link.href = source.url;
  link.textContent = source.name;
  byId("catalogue-description").textContent = ` · ${source.description}`;
  byId("catalogue-credit").hidden = false;
}

function fillEditor(filament) {
  editorColor = filament;
  byId("filament-name").value = filament.name ?? "";
  byId("filament-brand").value = filament.manufacturer ?? "";
  byId("filament-material").value = filament.material ?? "PLA";
  hexInput.value = filament.hex ?? "";
  labInputs.forEach((input, index) => { input.value = filament.lab?.[index] ?? ""; });
  byId("form-error").textContent = "";
  updateEditorColorSource();
}

function updateEditorColorSource(message = "") {
  const entered = labInputs.filter((input) => input.value !== "").length;
  const prediction = entered === labInputs.length ? (editorColor.lab_provenance === "derived" ? "Predictions will use Lab derived from hex." : "Predictions will use measured CIELAB.")
    : entered ? "Complete all three CIELAB fields to use measurements."
    : "Predictions will use a hex estimate.";
  byId("editor-color-source").textContent = `${colorSource(editorColor)}. ${message}${prediction}`;
}

function openEditor(slot) {
  editSlot = slot;
  form.reset();
  const filament = palette.find((entry) => entry.slot === slot);
  const extraCount = palette.filter(({ optional }) => optional === "extra").length;
  fillEditor(filament ?? extraFilamentSuggestions[extraCount] ?? {});
  byId("edit-heading").textContent = `${filament ? "Edit" : "Add"} filament · Slot ${slot}`;
  byId("remove-slot").hidden = !filament?.optional;
  byId("remove-slot").disabled = false;
  applyButton.disabled = false;
  byId("close-dialog").disabled = false;
  for (const input of [searchInput, brandInput, typeInput]) input.value = "";
  catalogueSync.hidden = true;
  if (catalogueDatabase.value) catalogueSource.textContent = "Checking catalogue download status…";
  editor.showModal();
  searchCatalogue();
  refreshCatalogueStatus();
}

async function searchCatalogue(offset = 0) {
  const generation = ++catalogueRequest;
  const status = byId("catalogue-status");
  const focusNewResult = offset > 0 && document.activeElement === catalogueMore;
  if (offset === 0) {
    catalogueResults.replaceChildren();
    catalogueMore.hidden = true;
  }
  catalogueMore.disabled = true;
  if (!catalogueDatabase.value) return;
  status.textContent = offset ? "Loading more swatches…" : "Searching…";
  const query = new URLSearchParams({
    q: searchInput.value.trim(), brand: brandInput.value.trim(), type: typeInput.value.trim(),
    offset, limit: 25, source: catalogueDatabase.value,
  });
  try {
    const { entries, total } = await request(`/api/filaments?${query}`);
    if (generation !== catalogueRequest || !editor.open) return;
    catalogueOffset = offset + entries.length;
    status.textContent = total ? `Showing ${catalogueOffset.toLocaleString()} of ${total.toLocaleString()} swatches.` : "No matching catalogue entries.";
    for (const entry of entries) {
      const button = element("button", "catalogue-option");
      button.type = "button";
      const label = element("span");
      const details = [
        entry.manufacturer, entry.type || entry.material, entry.hex,
        entry.lab && entry.lab_provenance !== "derived" ? "Measured CIELAB" : entry.origin === "manual" ? "Custom hex" : "Catalogue hex",
        entry.origin === "manual" ? "Local entry" : "",
      ];
      label.append(element("span", "slot-name", entry.name), element("span", "slot-detail", details.filter(Boolean).join(" · ")));
      button.append(swatch(entry.hex), label);
      button.addEventListener("click", () => {
        const source = entry.origin === "manual" ? "Local catalogue" : catalogues[catalogueDatabase.value].name;
        fillEditor({ ...entry, source });
        byId("filament-name").focus();
      });
      catalogueResults.append(button);
    }
    catalogueMore.hidden = entries.length === 0 || catalogueOffset >= total;
    if (focusNewResult && [document.body, catalogueMore].includes(document.activeElement)) {
      catalogueResults.children[offset]?.focus();
    }
  } catch (error) {
    if (generation === catalogueRequest && editor.open) status.textContent = error.message;
  } finally {
    if (generation === catalogueRequest && editor.open) catalogueMore.disabled = false;
  }
}

async function refreshCatalogueStatus(sync = false, refreshResults = false) {
  clearTimeout(cataloguePoll);
  const generation = ++catalogueStatusRequest;
  const current = () => generation === catalogueStatusRequest && editor.open;
  const source = catalogueDatabase.value;
  if (!source) return;
  const query = new URLSearchParams({ source });
  const name = catalogues[source].name;
  let startError = "";
  if (sync) {
    catalogueSync.disabled = true;
    catalogueSource.textContent = "Starting catalogue download…";
    try {
      await request(`/api/catalogue/sync?${query}`, { method: "POST" });
      refreshResults = true;
    } catch (error) {
      startError = error.message;
    }
  }
  if (!current()) return;
  try {
    const { count, last_success: lastSuccess, error, stale, syncing, can_sync: canSync } = await request(`/api/catalogue?${query}`);
    if (!current()) return;
    catalogueSync.hidden = !canSync;
    catalogueSync.disabled = syncing;
    catalogueSync.textContent = count ? "Refresh catalogue" : "Download catalogue";
    const date = lastSuccess ? new Date(lastSuccess) : null;
    const details = [
      count ? `${count.toLocaleString()} cached swatches from ${name}.` : `No swatches from ${name} have been downloaded.`,
    ];
    if (date && Number.isFinite(date.getTime())) details.push(`Last updated ${date.toLocaleString()}.`);
    if (stale && count) details.push("The cached catalogue is out of date.");
    if (syncing) details.push(count ? "Downloading updates. Cached swatches are still available." : "Downloading catalogue…");
    if (!canSync) details.push("The server maintains this download.");
    if (startError) details.push(`Could not start the download. ${startError}`);
    if (error && !syncing) details.push(`The last download failed. ${error}`);
    catalogueSource.textContent = details.join(" ");
    if (syncing) {
      cataloguePoll = setTimeout(() => refreshCatalogueStatus(false, true), 1000);
    } else if (refreshResults) {
      clearTimeout(catalogueTimer);
      searchCatalogue();
    }
  } catch (error) {
    if (!current()) return;
    catalogueSource.textContent = `Could not check the catalogue download. ${startError || error.message}`;
    catalogueSync.disabled = false;
    if (refreshResults) cataloguePoll = setTimeout(() => refreshCatalogueStatus(false, true), 3000);
  }
}

hexInput.addEventListener("input", () => {
  if (hexInput.value.toUpperCase() === (editorColor.hex ?? "").toUpperCase()) return;
  const hadLab = labInputs.some((input) => input.value !== "");
  labInputs.forEach((input) => { input.value = ""; });
  editorColor = { hex: hexInput.value };
  updateEditorColorSource(hadLab ? "CIELAB values cleared. " : "");
});
for (const input of labInputs) {
  input.addEventListener("input", () => {
    editorColor = { hex: hexInput.value };
    updateEditorColorSource();
  });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = labInputs.map(({ value }) => value);
  const hasLab = values.some(Boolean);
  const errorNode = byId("form-error");
  const filament = {
    name: byId("filament-name").value.trim(),
    manufacturer: byId("filament-brand").value.trim(),
    material: byId("filament-material").value.trim(),
    hex: hexInput.value.toUpperCase(),
    lab: hasLab ? values.map(Number) : null,
    lab_provenance: hasLab ? (editorColor.lab_provenance || "measured") : null,
    td_mm: editorColor.td_mm ?? null,
  };
  if (!filament.name || !filament.material || (hasLab && !values.every(Boolean))) {
    errorNode.textContent = "Enter a name and material, and complete all three measured Lab fields if used.";
    return;
  }
  const slot = editSlot;
  if (byId("save-catalogue").checked) {
    const busyButtons = [applyButton, byId("close-dialog"), byId("remove-slot")];
    busyButtons.forEach((button) => { button.disabled = true; });
    try {
      const query = new URLSearchParams({ source: catalogueDatabase.value });
      await postJSON(`/api/filaments?${query}`, { ...filament, manufacturer: filament.manufacturer || "Unspecified" });
    } catch (error) {
      errorNode.textContent = `${error.message} Clear the save checkbox to use this filament in the palette.`;
      return;
    } finally {
      busyButtons.forEach((button) => { button.disabled = false; });
    }
  }
  const previous = palette.find((entry) => entry.slot === slot);
  const { synthetic, source } = editorColor;
  const updated = { ...filament, slot, synthetic, source, optional: previous ? previous.optional : "extra" };
  updatePalette(previous ? palette.map((entry) => entry.slot === slot ? updated : entry) : [...palette, updated]);
  editor.close();
  byId("palette-slots").children[slot - 1]?.focus();
});
editor.addEventListener("cancel", (event) => { if (applyButton.disabled) event.preventDefault(); });
editor.addEventListener("close", () => {
  ++catalogueRequest;
  ++catalogueStatusRequest;
  clearTimeout(catalogueTimer);
  clearTimeout(cataloguePoll);
});
byId("close-dialog").addEventListener("click", () => editor.close());
byId("remove-slot").addEventListener("click", () => {
  updatePalette(palette.filter(({ slot }) => slot !== editSlot));
  editor.close();
  byId("palette-slots").children[Math.min(editSlot, palette.length) - 1]?.focus();
});
byId("restore-black").addEventListener("click", () => updatePalette([...palette.slice(0, 3), examplePalette[3], ...palette.slice(3)]));
byId("add-slot").addEventListener("click", () => openEditor(palette.length + 1));
for (const input of [searchInput, brandInput, typeInput]) {
  input.addEventListener("input", () => {
    ++catalogueRequest;
    clearTimeout(catalogueTimer);
    catalogueMore.hidden = true;
    catalogueTimer = setTimeout(() => searchCatalogue(), 180);
  });
}
catalogueMore.addEventListener("click", () => searchCatalogue(catalogueOffset));
catalogueSync.addEventListener("click", () => refreshCatalogueStatus(true));
catalogueDatabase.addEventListener("change", () => {
  try { localStorage.setItem(cataloguePreference, catalogueDatabase.value); } catch { /* Storage is optional. */ }
  clearTimeout(catalogueTimer);
  catalogueSync.hidden = true;
  catalogueSource.textContent = "Checking catalogue download status…";
  updateCatalogueCredit();
  searchCatalogue();
  refreshCatalogueStatus();
});

byId("load-demo").addEventListener("click", () => loadModel());
byId("upload").addEventListener("click", () => byId("file").click());
byId("file").addEventListener("change", (event) => {
  const [file] = event.target.files;
  if (file) loadModel(file);
  event.target.value = "";
});
for (const viewer of [byId("viewer"), byId("prediction-viewer")]) {
  viewer.addEventListener("dragover", (event) => {
    event.preventDefault();
    viewer.classList.add("drag-over");
  });
  viewer.addEventListener("dragleave", () => viewer.classList.remove("drag-over"));
  viewer.addEventListener("drop", (event) => {
    event.preventDefault();
    viewer.classList.remove("drag-over");
    const [file] = event.dataTransfer.files;
    if (file) loadModel(file);
  });
}
byId("download").addEventListener("click", () => {
  if (!solution) return;
  const payload = {
    model: modelName,
    mix_model: solution.mix_model,
    step_percent: 10,
    filaments: palette,
    warnings: [...new Set([...(scene.warnings ?? []), ...(solution.warnings ?? [])])],
    recipes: solution.recipes.map(({ indices, ratios, ...recipe }, index) => ({
      ...recipe,
      target_hex: scene.targets[index].hex,
      mix: indices.map((filamentIndex, mixIndex) => ({ slot: palette[filamentIndex].slot, ratio: ratios[mixIndex] })),
    })),
  };
  downloadBlob(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }), "chroma-recipes.json");
});

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadFilename(response, fallback) {
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  return encodedName ? decodeURIComponent(encodedName) : disposition.match(/filename="([^"]+)"/i)?.[1] ?? fallback;
}

function updateExportControls() {
  const target = conversionTargets[byId("conversion-slicer").value];
  const disabled = !target?.available || Boolean(activeExport) || loadingModel || !solution?.recipes.length;
  const convertButton = byId("convert");
  convertButton.disabled = disabled;
  convertButton.querySelector("span").textContent = activeExport === "model" ? "Converting…" : "Download converted 3MF";
  const swatchButton = byId("download-swatches");
  swatchButton.disabled = disabled || !selectedSwatches.size;
  swatchButton.querySelector("span").textContent = activeExport === "swatches" ? "Creating test swatches…" : "Download test swatches";
  const count = byId("swatch-selection");
  const selectionText = `${selectedSwatches.size} selected · ${maxSwatchCount} maximum`;
  if (count.textContent !== selectionText) count.textContent = selectionText;
  for (const checkbox of byId("recipes").querySelectorAll(".swatch-select")) {
    checkbox.disabled = loadingModel || (!checkbox.checked && selectedSwatches.size >= maxSwatchCount);
  }
}

function updateConversionTarget() {
  const target = conversionTargets[byId("conversion-slicer").value];
  byId("conversion-target").textContent = target?.profile ?? "";
  byId("conversion-note").textContent = !target?.available
    ? `${target?.name ?? "3MF"} export is unavailable on this server. You can still preview models and download recipe plans.`
    : target.portable
      ? "Open in OrcaSlicer 2.5.3 with your own printer and actual nozzle selected. Apply the published color settings, review layer height and filament mapping, then arrange and slice. No printer preset is included."
      : `Export replaces the original printer, process and filament presets with those shown above. Review the project and physical slot mapping in ${target.name} before printing.`;
  updateExportControls();
}

byId("conversion-slicer").addEventListener("change", () => {
  try { localStorage.setItem("chroma.export-slicer", byId("conversion-slicer").value); } catch { /* Storage is optional. */ }
  updateConversionTarget();
});

byId("convert").addEventListener("click", async () => {
  const slicer = byId("conversion-slicer").value;
  const target = conversionTargets[slicer];
  if (!target?.available || !solution || activeExport || loadingModel) return;
  const settings = { ...solveSettings(), slicer };
  const file = modelFile;
  const requestId = modelRequest;
  activeExport = "model";
  updateExportControls();
  setStatus(`Creating ${target.name} project…`);
  try {
    let source = file;
    let sourceName = file?.name;
    if (!source) {
      const response = await fetch("/api/demo.3mf");
      if (!response.ok) throw new Error(await responseError(response));
      source = await response.blob();
      sourceName = downloadFilename(response, "chroma-color-reference.3mf");
    }
    const body = new FormData();
    body.append("file", source, sourceName);
    body.append("settings", JSON.stringify(settings));
    const response = await fetch("/api/convert", { method: "POST", body });
    if (!response.ok) throw new Error(await responseError(response));
    const filename = downloadFilename(response, `${sourceName.replace(/\.3mf$/i, "")}-ss_chroma.3mf`);
    downloadBlob(await response.blob(), filename);
    if (requestId === modelRequest) setStatus("");
  } catch (error) {
    if (requestId === modelRequest) setStatus(error.message, true);
  } finally {
    activeExport = undefined;
    updateExportControls();
  }
});

byId("download-swatches").addEventListener("click", async () => {
  const slicer = byId("conversion-slicer").value;
  if (!conversionTargets[slicer]?.available || !solution || activeExport || loadingModel || !selectedSwatches.size) return;
  const settings = solveSettings();
  settings.targets = settings.targets.filter((hex) => selectedSwatches.has(hex));
  const requestId = modelRequest;
  activeExport = "swatches";
  updateExportControls();
  setStatus("Creating test swatches…");
  try {
    const response = await fetch("/api/swatches", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...settings, slicer }),
    });
    if (!response.ok) throw new Error(await responseError(response));
    downloadBlob(await response.blob(), "chroma-test-swatches.zip");
    if (requestId === modelRequest) setStatus("");
  } catch (error) {
    if (requestId === modelRequest) setStatus(error.message, true);
  } finally {
    activeExport = undefined;
    updateExportControls();
  }
});

function buildGeometry(meshes) {
  let count = 0;
  const low = [Infinity, Infinity, Infinity];
  const high = [-Infinity, -Infinity, -Infinity];
  for (const mesh of meshes) {
    count += mesh.triangles.length;
    for (const vertex of mesh.vertices) {
      for (let axis = 0; axis < 3; axis += 1) {
        low[axis] = Math.min(low[axis], vertex[axis]);
        high[axis] = Math.max(high[axis], vertex[axis]);
      }
    }
  }
  const center = high.map((coordinate, axis) => (coordinate + low[axis]) / 2);
  const diameter = Math.hypot(...high.map((coordinate, axis) => coordinate - low[axis])) || 1;
  const positions = new Float32Array(count * 9);
  const normals = new Float32Array(count * 9);
  const colors = [];
  for (const mesh of meshes) {
    mesh.triangles.forEach(([a, b, c], index) => {
      const vertices = [mesh.vertices[a], mesh.vertices[b], mesh.vertices[c]];
      const [x, y, z] = vertices[1].map((coordinate, axis) => coordinate - vertices[0][axis]);
      const [i, j, k] = vertices[2].map((coordinate, axis) => coordinate - vertices[0][axis]);
      const normal = [y * k - z * j, z * i - x * k, x * j - y * i];
      const length = Math.hypot(...normal) || 1;
      const offset = colors.length * 9;
      colors.push(mesh.colors[index]);
      vertices.forEach((vertex, vertexIndex) => {
        const start = offset + vertexIndex * 3;
        positions.set(vertex.map((coordinate, axis) => (coordinate - center[axis]) * 2 / diameter), start);
        normals.set(normal.map((coordinate) => coordinate / length), start);
      });
    });
  }
  return { positions, normals, colors };
}

const vertexSource = `
  attribute vec3 a_position;
  attribute vec3 a_normal;
  attribute vec3 a_color;
  uniform mat3 u_view;
  uniform vec2 u_scale;
  varying vec3 v_color;

  void main() {
    vec3 position = u_view * a_position;
    vec3 normal = u_view * a_normal;
    vec3 key_light = normalize(vec3(-0.45, 0.65, 1.0));
    float diffuse = max(dot(normal, key_light), 0.0);
    v_color = a_color * (0.68 + 0.32 * diffuse);
    gl_Position = vec4(position.xy * u_scale, -position.z * 0.5, 1.0);
  }
`;

const fragmentSource = `
  precision mediump float;
  varying vec3 v_color;

  void main() {
    gl_FragColor = vec4(v_color, 1.0);
  }
`;

function compileShader(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
  return shader;
}

function colorComponents(hex) {
  const rgb = /^#[0-9a-f]{6}$/i.test(hex) ? Number.parseInt(hex.slice(1), 16) : 0xa0a0a0;
  return [(rgb >> 16) / 255, ((rgb >> 8) & 255) / 255, (rgb & 255) / 255];
}

function createRenderer(canvas, isPrediction = false) {
  const gl = canvas.getContext("webgl", { antialias: true, alpha: true });
  if (!gl) return null;
  const program = gl.createProgram();
  gl.attachShader(program, compileShader(gl, gl.VERTEX_SHADER, vertexSource));
  gl.attachShader(program, compileShader(gl, gl.FRAGMENT_SHADER, fragmentSource));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.enable(gl.DEPTH_TEST);

  const viewLocation = gl.getUniformLocation(program, "u_view");
  const scaleLocation = gl.getUniformLocation(program, "u_scale");
  const buffers = {};
  for (const name of ["position", "normal", "color"]) {
    const location = gl.getAttribLocation(program, `a_${name}`);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.vertexAttribPointer(location, 3, gl.FLOAT, false, 0, 0);
    gl.enableVertexAttribArray(location);
    buffers[name] = buffer;
  }
  let geometry;
  let visible = false;

  function loadBuffer(name, data) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffers[name]);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  }

  function setColors(predictions) {
    visible = Boolean(geometry && (!isPrediction || predictions));
    if (visible) {
      const values = new Float32Array(geometry.colors.length * 9);
      const cache = new Map();
      geometry.colors.forEach((original, triangle) => {
        const hex = predictions?.get(original) ?? original;
        if (!cache.has(hex)) cache.set(hex, colorComponents(hex));
        const color = cache.get(hex);
        for (let vertex = 0; vertex < 3; vertex += 1) values.set(color, triangle * 9 + vertex * 3);
      });
      loadBuffer("color", values);
    }
    scheduleRender();
  }

  return {
    setColors,
    setGeometry(next) {
      geometry = next;
      loadBuffer("position", next.positions);
      loadBuffer("normal", next.normals);
      setColors(null);
    },
    draw(view, zoom) {
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(canvas.clientWidth * pixelRatio));
      const height = Math.max(1, Math.round(canvas.clientHeight * pixelRatio));
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      gl.viewport(0, 0, width, height);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      if (visible) {
        const scale = Math.min(width, height) * zoom;
        gl.uniformMatrix3fv(viewLocation, false, view);
        gl.uniform2f(scaleLocation, scale / width, scale / height);
        gl.drawArrays(gl.TRIANGLES, 0, geometry.positions.length / 3);
      }
    },
  };
}

function initializeRenderer(canvas, isPrediction) {
  try {
    return createRenderer(canvas, isPrediction);
  } catch (error) {
    console.error("Could not initialize the 3D preview", error);
    return null;
  }
}

const canvases = [byId("model"), byId("prediction-model")];
const originalRenderer = initializeRenderer(canvases[0], false);
const predictionRenderer = initializeRenderer(canvases[1], true);
let yaw;
let pitch;
let zoom;
let frame;

function scheduleRender() {
  if (frame !== undefined) return;
  frame = requestAnimationFrame(() => {
    frame = undefined;
    const sinYaw = Math.sin(yaw);
    const cosYaw = Math.cos(yaw);
    const sinPitch = Math.sin(pitch);
    const cosPitch = Math.cos(pitch);
    const view = [
      cosYaw, -sinYaw * sinPitch, sinYaw * cosPitch,
      sinYaw, cosYaw * sinPitch, -cosYaw * cosPitch,
      0, cosPitch, sinPitch,
    ];
    originalRenderer?.draw(view, zoom);
    predictionRenderer?.draw(view, zoom);
  });
}

function resetCamera() {
  const reference = scene?.reference_test;
  yaw = reference ? 0.08 : 0.55;
  pitch = reference ? 0.95 : 0.29;
  zoom = 0.96;
  scheduleRender();
}

function orbit(deltaYaw, deltaPitch) {
  yaw += deltaYaw;
  pitch = Math.max(-1.48, Math.min(1.48, pitch + deltaPitch));
  scheduleRender();
}

function adjustZoom(factor) {
  zoom = Math.max(0.35, Math.min(4, zoom * factor));
  scheduleRender();
}

const sizeObserver = new ResizeObserver(scheduleRender);
for (const canvas of canvases) {
  sizeObserver.observe(canvas);
  let pointer = null;
  canvas.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || event.button !== 0) return;
    pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (pointer?.id !== event.pointerId) return;
    orbit((event.clientX - pointer.x) * 0.012, (event.clientY - pointer.y) * 0.012);
    pointer.x = event.clientX;
    pointer.y = event.clientY;
  });
  canvas.addEventListener("lostpointercapture", () => { pointer = null; });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    const multiplier = event.deltaMode === 1 ? 12 : event.deltaMode === 2 ? canvas.clientHeight : 1;
    adjustZoom(Math.exp(-event.deltaY * multiplier * 0.001));
  }, { passive: false });
  canvas.addEventListener("keydown", (event) => {
    switch (event.key) {
      case "ArrowLeft": orbit(-0.13, 0); break;
      case "ArrowRight": orbit(0.13, 0); break;
      case "ArrowUp": orbit(0, 0.13); break;
      case "ArrowDown": orbit(0, -0.13); break;
      case "+": case "=": adjustZoom(1.12); break;
      case "-": adjustZoom(1 / 1.12); break;
      case "Home": resetCamera(); break;
      default: return;
    }
    event.preventDefault();
  });
}
byId("reset").addEventListener("click", resetCamera);
byId("zoom-out").addEventListener("click", () => adjustZoom(1 / 1.2));
byId("zoom-in").addEventListener("click", () => adjustZoom(1.2));

renderPalette();
resetCamera();
loadModel();

request("/api/config").then(({ persistent_catalogue: canSave, max_upload_bytes: maxUpload, max_filaments: maxSlots, conversion_targets: targets, default_conversion_target: defaultTarget, catalogues: sources, default_catalogue: defaultSource }) => {
  maxFilaments = maxSlots;
  updatePaletteCapacity();
  catalogues = sources;
  for (const [source, { name }] of Object.entries(catalogues)) {
    const option = element("option", "", name);
    option.value = source;
    catalogueDatabase.append(option);
  }
  let preferredSource;
  try { preferredSource = localStorage.getItem(cataloguePreference); } catch { /* Storage is optional. */ }
  catalogueDatabase.value = Object.hasOwn(catalogues, preferredSource) ? preferredSource : defaultSource;
  catalogueDatabase.disabled = false;
  updateCatalogueCredit();
  if (editor.open) {
    searchCatalogue();
    refreshCatalogueStatus();
  }
  byId("save-catalogue-option").hidden = !canSave;
  if (Number.isFinite(maxUpload)) byId("file").dataset.maxBytes = maxUpload;
  conversionTargets = targets;
  const selector = byId("conversion-slicer");
  for (const [slicer, { name, available }] of Object.entries(conversionTargets)) {
    const option = element("option", "", available ? name : `${name} (unavailable)`);
    option.value = slicer;
    selector.append(option);
  }
  let savedTarget;
  try { savedTarget = localStorage.getItem("chroma.export-slicer"); } catch { /* Storage is optional. */ }
  const preferred = [savedTarget, defaultTarget, ...Object.keys(conversionTargets)].find((slicer) => Object.hasOwn(conversionTargets, slicer) && conversionTargets[slicer].available);
  if (preferred) selector.value = preferred;
  selector.disabled = !selector.options.length;
  updateConversionTarget();
}).catch(() => {
  catalogueSource.textContent = "Could not load filament databases. You can still enter filament details manually.";
  updateConversionTarget();
});
