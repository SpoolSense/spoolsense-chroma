"use strict";

const { configureMeasurementDevices, loadMeasurementSelection, measurementSelection, openNixMeasurement } = window.ChromaMeasurements;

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
let cancelPlateSelection;
let activeExport;
let conversionTargets = {};
const defaultSwatchCount = 12;
const maxSwatchCount = 36;
let selectedSwatches = new Set();
let recipeOverrides = new Map();
let activePrintCalibration;
let activeResponseProfile;
let reviewedResponseProfile;
let responseProfileBusy = false;
const automaticStepPercent = 10;
const maxRecipeComponents = 3;
let maxExtraDeltaE = 2;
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
let advancedOptions = false;
let paletteDrag;
let cancelledPalettePointer;
let suppressPaletteClick = false;

function finishPaletteDrag() {
  const drag = paletteDrag;
  paletteDrag = undefined;
  if (!drag) return;
  if (drag.moving) cancelledPalettePointer = drag.pointerId;
  cancelAnimationFrame(drag.scrollFrame);
  drag.row.classList.remove("slot-dragging");
  byId("palette-slots").querySelectorAll(".slot-drop-target").forEach(row => row.classList.remove("slot-drop-target"));
  if (drag.row.hasPointerCapture(drag.pointerId)) drag.row.releasePointerCapture(drag.pointerId);
  return drag;
}

function paletteDropTarget(drag) {
  const list = byId("palette-slots");
  const row = document.elementFromPoint(drag.x, drag.y)?.closest(".slot-row");
  list.querySelectorAll(".slot-drop-target").forEach(item => item.classList.remove("slot-drop-target"));
  drag.to = row?.parentElement === list ? Number(row.dataset.index) : undefined;
  if (drag.to !== undefined && drag.to !== drag.from) row.classList.add("slot-drop-target");
}

function scrollPaletteDrag() {
  const drag = paletteDrag;
  if (!drag?.moving) return;
  const direction = drag.y < 48 ? -1 : drag.y > window.innerHeight - 48 ? 1 : 0;
  if (direction) window.scrollBy(0, direction * 12);
  paletteDropTarget(drag);
  drag.scrollFrame = requestAnimationFrame(scrollPaletteDrag);
}

function startPaletteDrag(event, row, from) {
  if (!event.isPrimary || event.button !== 0 || palette.length < 2) return;
  // Leave touch scrolling available on the filament itself; its grip handles dragging.
  if (event.pointerType !== "mouse" && !event.target.closest(".slot-grip")) return;
  finishPaletteDrag();
  cancelledPalettePointer = undefined;
  paletteDrag = { row, from, to: from, pointerId: event.pointerId,
    startX: event.clientX, startY: event.clientY, x: event.clientX, y: event.clientY };
}

window.addEventListener("pointermove", event => {
  const drag = paletteDrag;
  if (!drag || drag.pointerId !== event.pointerId) return;
  drag.x = event.clientX;
  drag.y = event.clientY;
  if (!drag.moving && Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
  event.preventDefault();
  if (!drag.moving) {
    drag.moving = true;
    drag.row.setPointerCapture(drag.pointerId);
    drag.row.classList.add("slot-dragging");
    scrollPaletteDrag();
  }
  paletteDropTarget(drag);
}, { passive: false });

window.addEventListener("pointerup", event => {
  const drag = paletteDrag?.pointerId === event.pointerId ? finishPaletteDrag() : undefined;
  if (cancelledPalettePointer === event.pointerId) {
    cancelledPalettePointer = undefined;
    // Completed and cancelled drags must not also open the filament editor.
    suppressPaletteClick = true;
    setTimeout(() => { suppressPaletteClick = false; }, 0);
  }
  if (drag?.moving) reorderPalette(drag.from, drag.to);
});
window.addEventListener("pointercancel", event => {
  if (paletteDrag?.pointerId === event.pointerId) finishPaletteDrag();
  if (cancelledPalettePointer === event.pointerId) cancelledPalettePointer = undefined;
});
window.addEventListener("blur", finishPaletteDrag);
window.addEventListener("keydown", event => {
  if (event.key === "Escape" && paletteDrag) {
    event.preventDefault();
    finishPaletteDrag();
  }
});
byId("palette-slots").addEventListener("click", event => {
  if (suppressPaletteClick) {
    event.preventDefault();
    event.stopPropagation();
  }
}, true);

function reorderPalette(from, to, { reveal = false } = {}) {
  if (!Number.isInteger(to) || to === from || to < 0 || to >= palette.length) return;
  const next = [...palette];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  const newIndices = new Map(next.map((filament, index) => [filament, index]));
  const overrides = new Map([...recipeOverrides].map(([hex, recipe]) => [hex, {
    ...recipe, indices: recipe.indices.map(index => newIndices.get(palette[index])),
  }]));
  updatePalette(next, { overrides });
  byId("palette-reorder-status").textContent = `${filamentTitle(moved)} moved to slot ${to + 1}.`;
  const grip = byId("palette-slots").querySelectorAll(".slot-grip")[to];
  grip.focus({ preventScroll: true });
  if (reveal) grip.scrollIntoView({ block: "nearest", inline: "nearest" });
}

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
  if (!response.ok) {
    const error = new Error(await responseError(response));
    error.status = response.status;
    throw error;
  }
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

function tdDetails({ td_mm: td, tdSource }) {
  return Number.isFinite(td) ? `TD ${td} mm${tdSource ? ` (${tdSource})` : ""}` : "";
}

function paletteUsesMixedMaterials() {
  return new Set(palette.map(({ material }) => material.trim().toLowerCase())).size > 1;
}

// Placeholder brand and material values say nothing about the filament, so they stay out of its title.
const placeholderIdentities = new Set(["unknown", "unspecified"]);

function filamentTitle(filament) {
  const name = filament.name?.trim() || "Unnamed filament";
  const brand = filament.manufacturer?.trim();
  const type = filament.type?.trim() || filament.material?.trim();
  return [brand, type].filter(value => value && !placeholderIdentities.has(value.toLocaleLowerCase())
    && !name.toLocaleLowerCase().includes(value.toLocaleLowerCase())).concat(name).join(" ");
}

function renderSelectedFilament() {
  const filament = { name: byId("filament-name").value, manufacturer: byId("filament-brand").value, material: byId("filament-material").value, type: editorColor.type };
  const summary = byId("selected-filament");
  summary.replaceChildren(element("strong", "", filamentTitle(filament)),
    element("span", "slot-detail", [byId("filament-material").value, colorSource(editorColor)].filter(Boolean).join(" · ")));
}

function renderPalette() {
  finishPaletteDrag();
  const list = byId("palette-slots");
  list.replaceChildren();
  for (const [index, filament] of palette.entries()) {
    const row = element("div", "slot-row");
    row.dataset.index = index;
    const grip = element("button", "slot-grip", "⠿");
    grip.type = "button";
    grip.disabled = palette.length < 2;
    grip.setAttribute("aria-label", `Reorder slot ${filament.slot}, ${filamentTitle(filament)}`);
    grip.setAttribute("aria-describedby", "palette-reorder-help");
    grip.title = "Drag to reorder. Use arrow keys to move a focused grip.";
    grip.addEventListener("keydown", event => {
      const destinations = { ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: palette.length - 1 };
      if (Object.hasOwn(destinations, event.key)) {
        event.preventDefault();
        reorderPalette(index, destinations[event.key], { reveal: true });
      }
    });
    row.addEventListener("pointerdown", event => startPaletteDrag(event, row, index));
    row.addEventListener("lostpointercapture", event => {
      if (event.target === row && paletteDrag?.pointerId === event.pointerId) finishPaletteDrag();
    });
    row.addEventListener("dragstart", event => event.preventDefault());
    const button = element("button", "slot");
    button.type = "button";
    button.setAttribute("aria-label", `Edit slot ${filament.slot}, ${filamentTitle(filament)}`);
    const text = element("span");
    const details = [filament.manufacturer, filament.material, filament.lab && filament.lab_provenance !== "derived" ? "Measured CIELAB" : "Hex estimate", colorSource(filament), tdDetails(filament)];
    const description = element("span", "slot-detail", details.filter(Boolean).join(" · "));
    description.id = `slot-${filament.slot}-details`;
    button.setAttribute("aria-describedby", description.id);
    text.append(element("span", "slot-name", filamentTitle(filament)), description);
    button.append(element("span", "slot-number", String(filament.slot).padStart(2, "0")), swatch(filament.hex), text, element("span", "chevron", "›"));
    button.addEventListener("click", () => openEditor(filament.slot));
    row.append(grip, button);
    list.append(row);
  }
  byId("material-warning").textContent = paletteUsesMixedMaterials() ? "Warning: mixed material types. Use matching materials for a print." : "";
  byId("palette-summary").textContent = palette.some(({ synthetic }) => synthetic) ? "Includes synthetic examples. Edit a slot to choose a catalogue color." : "Loaded filament colors";
  renderPredictionOptions();
  updatePaletteCapacity();
}

function updatePaletteCapacity() {
  byId("capacity").textContent = maxFilaments === undefined ? String(palette.length) : `${palette.length} / ${maxFilaments}`;
  const paletteFull = maxFilaments !== undefined && palette.length >= maxFilaments;
  byId("add-slot").disabled = paletteFull;
  const restoreBlack = byId("restore-black");
  restoreBlack.hidden = palette.some(({ optional }) => optional === "black");
  restoreBlack.disabled = paletteFull;
  updatePaletteAdvisorAvailability();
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
    checkbox.hidden = !advancedOptions;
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
  renderPredictionOptions();
  byId("advanced-settings").hidden = !advancedOptions;
  byId("advanced-toggle").setAttribute("aria-expanded", String(advancedOptions));
  document.querySelectorAll("[data-advanced-only]").forEach((node) => { node.hidden = !advancedOptions; });
  showMessage("custom-prediction-note", !advancedOptions
    && (byId("prediction-mode").value !== "automatic" || solution?.recipes.some(({ overridden }) => overridden)
      || byId("prefer-fewer-filaments").checked || activePrintCalibration)
    ? "Custom color settings are active. Open Advanced to review them." : "");
  const rows = byId("recipes");
  rows.replaceChildren();
  byId("download").disabled = !solution?.recipes.length || loadingModel;
  renderWarnings();
  refreshPrintCalibration();
  refreshResponseProfile();
  updatePaletteAdvisorAvailability();
  renderFilamentUsage();

  if (!solution) {
    updateExportControls();
    return;
  }
  let poorMatches = 0;
  const tiles = new Map(scene.reference_test?.tiles.map((tile) => [tile.hex, tile]));
  const mode = solution.prediction?.mode;
  const scannerHexOnly = mode === "td1s-sidewall";
  const methods = {
    "spool-response": "Printed response estimate",
    "td1s-sidewall": "TD1S sidewall estimate",
    "color-only": "Color-based estimate",
    "td-experimental": "Experimental color + TD",
    "color-only-missing-td": scannerHexOnly ? "Scanner hex only: missing TD" : "Color-based estimate: TD unavailable",
    "single-filament": "Single filament: no mixing",
    "measured-recipe": "Measured printed recipe",
  };
  solution.recipes.forEach((recipe, index) => {
    const row = element("tr");
    const { hex } = scene.targets[index];
    const targetCell = hexCell(hex, true, tiles.get(hex));
    const predictedCell = hexCell(recipe.predicted_hex);
    predictedCell.append(element("small", "match-label", methods[recipe.prediction_source] || "Color-based estimate"));
    if (mode !== "color-only" && recipe.color_only_comparison) {
      const comparison = recipe.color_only_comparison;
      const basis = scannerHexOnly ? "scanner hex only" : mode === "spool-response" ? "raw palette" : "color-based estimate";
      const compared = element("small", "match-label", `Same recipe, ${basis}: ${comparison.predicted_hex} · ΔE ${comparison.delta_e.toFixed(1)}`);
      compared.hidden = !advancedOptions;
      predictedCell.append(compared);
    }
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
    const actions = element("div", "recipe-actions");
    const edit = element("button", "button secondary", "Edit recipe");
    edit.type = "button";
    edit.id = `edit-recipe-${hex.slice(1)}`;
    edit.setAttribute("aria-label", `Edit recipe for ${hex}`);
    edit.setAttribute("aria-haspopup", "dialog");
    edit.disabled = loadingModel;
    edit.hidden = !advancedOptions;
    edit.addEventListener("click", () => openRecipeEditor(hex, recipe, tiles.get(hex)));
    actions.append(edit);
    const sample = element("button", "button secondary recipe-sample", "Download sample");
    sample.type = "button";
    sample.setAttribute("aria-label", `Download sample for ${hex}`);
    sample.addEventListener("click", () => downloadColorSamples(hex));
    actions.append(sample);
    const coupon = element("button", "button secondary recipe-coupon", "Download coupon");
    coupon.type = "button";
    coupon.setAttribute("aria-label", `Download coupon for ${hex}`);
    coupon.title = "40 × 24 × 4 mm upright coupon for the Nix fixture";
    coupon.addEventListener("click", () => downloadColorSamples(hex, true));
    actions.append(coupon);
    if (recipe.overridden) actions.append(element("span", "", "Manual"));
    if (recipe.calibrated) actions.append(element("span", "measured-recipe", "Measured recipe"));
    mixCell.append(actions);
    const single = recipe.single_filament_alternative;
    if (single && (recipe.indices.length > 1 || single.indices[0] !== recipe.indices[0])) {
      const slot = single.indices[0] + 1;
      const alternative = element("div", "recipe-actions");
      alternative.hidden = !advancedOptions;
      alternative.append(element("small", "", `Single-filament option: slot ${slot} · predicted ΔE ${single.delta_e.toFixed(1)}`));
      const useSingle = element("button", "button secondary", `Use only slot ${slot}`);
      useSingle.type = "button";
      useSingle.disabled = loadingModel;
      useSingle.setAttribute("aria-label", `Use only slot ${slot} for ${hex}`);
      useSingle.addEventListener("click", async () => {
        const overrides = new Map(recipeOverrides);
        overrides.set(hex, { indices: single.indices, ratios: [1] });
        const result = await solve({ overrides, keepPreviousOnError: true });
        if (result?.error) setStatus(result.error, true);
      });
      alternative.append(useSingle);
      mixCell.append(alternative);
    }
    const metricCell = element("td");
    const metric = element("span", recipe.out_of_gamut ? "metric caution" : "metric", Number(recipe.delta_e).toFixed(1));
    metricCell.append(metric);
    if (recipe.out_of_gamut) {
      poorMatches += 1;
      metricCell.append(element("span", "match-label", "Poor predicted match"));
      metricCell.append(element("span", "match-label", "Sample print recommended"));
    }
    row.append(targetCell, predictedCell, mixCell, metricCell);
    rows.append(row);
  });
  const count = solution.recipes.length;
  const caution = poorMatches ? ` · ${poorMatches} poor predicted ${poorMatches === 1 ? "match" : "matches"}` : "";
  byId("results-summary").textContent = `${count} ${count === 1 ? "target" : "targets"} · ${automaticStepPercent}% automatic mixing steps${caution}`;
  updateExportControls();
}

byId("advanced-toggle").addEventListener("click", () => {
  advancedOptions = !advancedOptions;
  renderRecipes();
});

function solveFilaments() {
  return palette.map(({ name, manufacturer, hex, material, lab, lab_provenance, td_mm, simulated }) => ({
    name, manufacturer: manufacturer || "Unspecified", material, hex,
    ...(simulated ? { simulated: true } : {}),
    lab: lab ?? null, lab_provenance: lab ? lab_provenance || "measured" : null, td_mm: td_mm ?? null,
  }));
}

function printCalibrationSettings(profile) {
  return profile ? { calibration: profile, print_context: profile.context } : {};
}

function solveSettings(targets = scene.targets.map(({ hex }) => hex), overrides = recipeOverrides, calibration = activePrintCalibration, responseProfile = activeResponseProfile, prediction = predictionSettings()) {
  const selectedOverrides = targets.filter((hex) => overrides.has(hex)).map((hex) => [hex, overrides.get(hex)]);
  return {
    targets,
    filaments: solveFilaments(),
    step_percent: automaticStepPercent,
    max_components: maxRecipeComponents,
    prefer_fewer_filaments: preferFewerFilaments.checked,
    max_extra_delta_e: maxExtraDeltaE,
    prediction,
    ...(selectedOverrides.length ? { overrides: Object.fromEntries(selectedOverrides) } : {}),
    ...printCalibrationSettings(calibration),
    ...(prediction.mode === "spool-response" && responseProfile
      ? { response_profile: responseProfile, print_context: responseProfile.context } : {}),
  };
}

function resolvedPredictionMode() {
  const mode = byId("prediction-mode").value;
  if (mode !== "automatic") return mode;
  return palette.every(({ scannerInput, hex, td_mm }) =>
    scannerInput && scannerInput.hex === hex && scannerInput.td_mm === td_mm) ? "td1s-sidewall" : "color-only";
}

function renderPredictionOptions() {
  const mode = resolvedPredictionMode();
  const automatic = byId("prediction-mode").value === "automatic";
  showMessage("automatic-prediction-note", mode === "color-only"
    ? "Uses your filament colors, including measurements you have applied. Transmission distance (TD) is not used."
    : automatic && mode === "td1s-sidewall" ? "Automatic is using the TD1S sidewall estimate." : "");
  byId("scanner-prediction-note").hidden = mode !== "td1s-sidewall";
  byId("td-prediction-options").hidden = mode !== "td-experimental";
}

function predictionSettings() {
  const mode = resolvedPredictionMode();
  if (mode !== "td-experimental") return { mode };
  const path = byId("td-path");
  const fraction = byId("td-cross-band");
  if (!path.value || !fraction.value || !path.checkValidity() || !fraction.checkValidity()) {
    throw new Error("Enter an optical path from 0.001 to 5 mm, and a cross-band fraction from 0 to 1.");
  }
  return { mode, effective_path_mm: Number(path.value), cross_band_fraction: Number(fraction.value) };
}

for (const id of ["prediction-mode", "td-path", "td-cross-band"]) {
  byId(id).addEventListener("change", () => {
    if (id === "prediction-mode" && byId("prediction-mode").value !== "spool-response") clearResponseProfile();
    const error = byId("prediction-settings-error");
    try { predictionSettings(); error.hidden = true; }
    catch (failure) { error.textContent = failure.message; error.hidden = false; }
    solve();
  });
}

function showSolution(result) {
  solution = result;
  renderRecipes();
  const colors = new Map(scene.targets.map(({ hex }, index) => [hex, result.recipes[index].predicted_hex]));
  predictionRenderer?.setColors(colors);
  showMessage("prediction-message", predictionRenderer ? "" : "WebGL is unavailable in this browser");
}

async function solve({ overrides = recipeOverrides, calibration = activePrintCalibration, responseProfile = activeResponseProfile, prediction, keepPreviousOnError = false } = {}) {
  const currentRequest = ++solveRequest;
  closePaletteAdvisor();
  const previous = keepPreviousOnError ? solution : undefined;
  solution = undefined;
  const usableTargets = scene?.targets.length;
  byId("results-summary").textContent = usableTargets ? "Calculating with the loaded palette…" : "No target colors to mix";
  renderRecipes();
  predictionRenderer?.setColors(null);
  showMessage("prediction-message", usableTargets ? "Calculating recipes…" : "No target colors to mix");
  if (!usableTargets) {
    activePrintCalibration = calibration;
    activeResponseProfile = responseProfile;
    if (prediction) byId("prediction-mode").value = prediction.mode;
    renderPredictionOptions();
    refreshPrintCalibration();
    refreshResponseProfile();
    return { applied: true };
  }
  try {
    const result = await postJSON("/api/solve", solveSettings(undefined, overrides, calibration, responseProfile, prediction));
    if (currentRequest !== solveRequest) return;
    activePrintCalibration = calibration;
    activeResponseProfile = responseProfile;
    refreshResponseProfile();
    if (prediction) byId("prediction-mode").value = prediction.mode;
    showSolution(result);
    recipeOverrides = overrides;
    return { applied: true };
  } catch (error) {
    if (currentRequest !== solveRequest) return;
    if (previous) {
      showSolution(previous);
    } else {
      byId("results-summary").textContent = error.message;
      showMessage("prediction-message", "Color preview unavailable");
    }
    return { error: error.message };
  }
}

function updatePalette(next, { overrides = new Map() } = {}) {
  const wasCalibrated = Boolean(activePrintCalibration || activeResponseProfile);
  clearResponseProfile();
  closeRecipeEditor();
  recipeOverrides = overrides;
  activePrintCalibration = undefined;
  printCalibrationConfirm.checked = false;
  palette = next.map((filament, index) => ({ ...filament, slot: index + 1 }));
  renderPalette();
  if (scene && !loadingModel) solve();
  if (wasCalibrated) setStatus("Print calibration cleared because the palette changed.");
}

function chooseModelPlate(plates) {
  const dialog = byId("plate-dialog");
  const select = byId("plate-choice");
  select.replaceChildren(...plates.map((plate) => {
    const option = document.createElement("option");
    option.value = plate.id;
    option.textContent = `${plate.id}. ${plate.name} (${plate.objects} objects)`;
    option.disabled = plate.objects === 0;
    return option;
  }));
  select.value = plates.find((plate) => plate.objects > 0)?.id ?? "";
  byId("plate-load").disabled = !select.value;
  return new Promise((resolve) => {
    const finish = (value) => {
      dialog.close();
      byId("plate-load").removeEventListener("click", accept);
      byId("plate-cancel").removeEventListener("click", cancel);
      dialog.removeEventListener("cancel", cancel);
      cancelPlateSelection = undefined;
      resolve(value);
    };
    const accept = () => finish(Number(select.value));
    const cancel = (event) => { event?.preventDefault(); finish(null); };
    cancelPlateSelection = cancel;
    byId("plate-load").addEventListener("click", accept);
    byId("plate-cancel").addEventListener("click", cancel);
    dialog.addEventListener("cancel", cancel);
    dialog.showModal();
  });
}

byId("change-plate").addEventListener("click", () => loadModel(modelFile));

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
  cancelPlateSelection?.();
  const currentRequest = ++modelRequest;
  ++solveRequest;
  closeRecipeEditor();
  closePaletteAdvisor();
  loadingModel = true;
  renderRecipes();
  setStatus(file ? "Reading 3MF…" : "Loading the color test…");
  try {
    let result = file
      ? await request("/api/preview", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file })
      : await request("/api/demo");
    if (currentRequest !== modelRequest) return;
    if (result.needs_plate_selection) {
      setStatus("Choose a plate to load.");
      const plate = await chooseModelPlate(result.plates);
      if (currentRequest !== modelRequest) return;
      if (plate === null) { setStatus(""); return; }
      setStatus(`Reading plate ${plate}…`);
      result = await request(`/api/preview?plate=${plate}`, {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
      });
      if (currentRequest !== modelRequest) return;
    }
    const geometry = buildGeometry(result.meshes);
    scene = result;
    recipeOverrides.clear();
    const reference = scene.reference_test;
    selectedSwatches = new Set(scene.targets.slice(0, reference ? maxSwatchCount : defaultSwatchCount).map(({ hex }) => hex));
    modelFile = file;
    modelName = file?.name ?? reference?.title ?? result.name ?? "Color test";
    const plateName = scene.plates?.find((plate) => plate.id === scene.selected_plate)?.name;
    byId("model-label").textContent = file ? `${modelName}${plateName ? ` · ${plateName}` : ""}` : `${modelName} · Built-in 3MF`;
    byId("change-plate").hidden = !(file && scene.plates?.length > 1);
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

const preferFewerFilaments = byId("prefer-fewer-filaments");
const filamentTolerance = byId("filament-tolerance");

function renderFilamentUsage() {
  const usage = solution?.filament_usage;
  const preference = usage?.preference_enabled
    ? ` · Best individual matches use ${usage.baseline_count} ${usage.baseline_count === 1 ? "slot" : "slots"}` : "";
  const details = usage
    ? `Uses ${usage.count} filament ${usage.count === 1 ? "slot" : "slots"} (${usage.used_slots.join(", ")})${preference}` : "";
  showMessage("filament-usage", details);
}

preferFewerFilaments.addEventListener("change", () => {
  const enabled = preferFewerFilaments.checked;
  for (const id of ["filament-tolerance-option", "filament-tolerance-help", "swatch-pinning-help"]) byId(id).hidden = !enabled;
  showMessage("filament-tolerance-error", "");
  if (!loadingModel) solve();
});
filamentTolerance.addEventListener("change", () => {
  const tolerance = filamentTolerance.valueAsNumber;
  if (!Number.isFinite(tolerance) || tolerance < 0 || tolerance > 5) {
    filamentTolerance.value = maxExtraDeltaE;
    showMessage("filament-tolerance-error", "Enter a maximum extra ΔE₀₀ from 0 to 5.");
  } else {
    showMessage("filament-tolerance-error", "");
    if (tolerance === maxExtraDeltaE) return;
    maxExtraDeltaE = tolerance;
    if (preferFewerFilaments.checked && !loadingModel) solve();
  }
});
filamentTolerance.addEventListener("keydown", (event) => {
  if (event.key === "Enter") filamentTolerance.blur();
});

const recipeDialog = byId("recipe-dialog");
const recipeForm = byId("recipe-form");
const recipeClose = byId("recipe-close");
const recipeApply = byId("recipe-apply");
const recipeRevert = byId("recipe-revert");
const recipeError = byId("recipe-error");
const recipeInputs = Array.from({ length: maxRecipeComponents }, (_, index) => ({
  slot: byId(`recipe-slot-${index + 1}`),
  share: byId(`recipe-share-${index + 1}`),
}));
let recipeEditor;
let recipePreviewTimer;
let recipePreviewRequest = 0;
let recipePreviewAbort;

function cancelRecipePreview() {
  clearTimeout(recipePreviewTimer);
  ++recipePreviewRequest;
  recipePreviewAbort?.abort();
}

function showRecipePreview(recipe) {
  byId("recipe-preview").replaceChildren(swatch(recipe.predicted_hex), element("code", "", recipe.predicted_hex));
  byId("recipe-preview-status").textContent = `Predicted ΔE ${recipe.delta_e.toFixed(1)}. Apply recipe to use this mix.`;
}

function selectedRecipeInputs() {
  return recipeInputs.filter(({ slot, share }) => slot.value !== "" && share.valueAsNumber !== 0);
}

function queueRecipePreview() {
  cancelRecipePreview();
  const session = recipeEditor;
  if (!session || session.saving) return;
  const selected = selectedRecipeInputs();
  const indices = selected.map(({ slot }) => Number(slot.value));
  const shares = selected.map(({ share }) => share.valueAsNumber);
  byId("recipe-preview").replaceChildren();
  if (!indices.length || new Set(indices).size !== indices.length ||
      shares.some(value => !Number.isInteger(value) || value < 10 || value > 100) ||
      shares.reduce((sum, value) => sum + value, 0) !== 100) {
    byId("recipe-preview-status").textContent = "Choose distinct slots totaling 100% to preview the mix.";
    return;
  }
  const generation = recipePreviewRequest;
  const current = () => recipeEditor === session && recipeDialog.open && generation === recipePreviewRequest;
  byId("recipe-preview-status").textContent = "Updating preview…";
  const settings = solveSettings([session.hex], new Map([[session.hex, { indices, ratios: shares.map(value => value / 100) }]]));
  recipePreviewTimer = setTimeout(async () => {
    recipePreviewAbort = new AbortController();
    try {
      const result = await request("/api/recipe-preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings), signal: recipePreviewAbort.signal,
      });
      if (current()) showRecipePreview(result.recipes[0]);
    } catch (error) {
      if (current()) byId("recipe-preview-status").textContent = `Preview unavailable: ${error.message}`;
    }
  }, 180);
}

function updateRecipeEditor() {
  const { saving } = recipeEditor;
  recipeApply.disabled = recipeRevert.disabled = recipeClose.disabled = saving;
  recipeApply.textContent = saving ? "Calculating…" : "Apply recipe";
  let total = 0;
  for (const { slot, share } of recipeInputs) {
    slot.disabled = saving;
    share.disabled = saving || !slot.value;
    if (!slot.value) share.value = "";
    if (Number.isFinite(share.valueAsNumber)) total += share.valueAsNumber;
  }
  const invalidTotal = total !== 100;
  byId("recipe-share-total").textContent = `Total ${total}% of 100%`;
  byId("recipe-share-total").classList.toggle("form-error", invalidTotal);
  for (const { slot, share } of recipeInputs) {
    share.setAttribute("aria-invalid", String(Boolean(slot.value) && invalidTotal));
  }
}

function openRecipeEditor(hex, recipe, tile) {
  if (!solution || loadingModel || recipeDialog.open) return;
  cancelRecipePreview();
  recipeEditor = { hex, saving: false };
  showRecipePreview(recipe);
  byId("recipe-target").replaceChildren(swatch(hex), element("span", "", tile ? `${tile.number}. ${tile.name} (${hex})` : hex));
  recipeInputs.forEach(({ slot, share }, index) => {
    slot.replaceChildren(new Option("Unused", ""), ...palette.map((filament, index) =>
      new Option(`Slot ${filament.slot} · ${filament.name}`, index)));
    slot.value = recipe.indices[index] ?? "";
    share.value = index < recipe.ratios.length ? Math.round(recipe.ratios[index] * 100) : "";
  });
  recipeError.textContent = "";
  recipeRevert.hidden = !recipe.overridden;
  updateRecipeEditor();
  recipeDialog.showModal();
}

function closeRecipeEditor() {
  cancelRecipePreview();
  recipeEditor = undefined;
  if (recipeDialog.open) recipeDialog.close();
}

async function applyRecipeOverride(override) {
  const session = recipeEditor;
  if (!session || session.saving) return;
  const next = new Map(recipeOverrides);
  if (override) next.set(session.hex, override);
  else next.delete(session.hex);
  cancelRecipePreview();
  session.saving = true;
  recipeError.textContent = "";
  updateRecipeEditor();
  const result = await solve({ overrides: next, keepPreviousOnError: true });
  if (recipeEditor !== session) return;
  if (result?.applied) {
    closeRecipeEditor();
    byId(`edit-recipe-${session.hex.slice(1)}`)?.focus();
  } else {
    session.saving = false;
    updateRecipeEditor();
    recipeError.textContent = result?.error || "Could not update this recipe.";
    queueRecipePreview();
    (override ? recipeApply : recipeRevert).focus();
  }
}

recipeClose.addEventListener("click", closeRecipeEditor);
recipeDialog.addEventListener("cancel", (event) => {
  if (recipeEditor?.saving) event.preventDefault();
});
recipeDialog.addEventListener("close", () => {
  cancelRecipePreview();
  if (!recipeDialog.open) recipeEditor = undefined;
});
recipeForm.addEventListener("input", () => {
  recipeError.textContent = "";
  updateRecipeEditor();
  queueRecipePreview();
});
recipeRevert.addEventListener("click", () => applyRecipeOverride());
recipeForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!recipeEditor || recipeEditor.saving) return;
  const selected = selectedRecipeInputs();
  const indices = selected.map(({ slot }) => Number(slot.value));
  const shares = selected.map(({ share }) => share.valueAsNumber);
  if (!indices.length || new Set(indices).size !== indices.length) {
    recipeError.textContent = "Choose one to three distinct filament slots.";
  } else if (shares.some((share) => !Number.isInteger(share) || share < 10 || share > 100)) {
    recipeError.textContent = "Enter 0% to leave a filament out, or a whole percentage from 10% to 100% to use it.";
  } else if (shares.reduce((total, share) => total + share, 0) !== 100) {
    recipeError.textContent = "The selected shares must add to 100%.";
  } else {
    applyRecipeOverride({ indices, ratios: shares.map((share) => share / 100) });
  }
});

const printCalibrationDialog = byId("print-calibration-dialog");
const printCalibrationForm = byId("print-calibration-form");
const printCalibrationTiles = byId("print-calibration-tiles");
const printCalibrationProfileFile = byId("print-calibration-profile-file");
const printCalibrationKeyFile = byId("print-calibration-key-file");
const printCalibrationConfirm = byId("print-calibration-confirm");
const printCalibrationActivate = byId("print-calibration-activate");
const printCalibrationFileStatus = byId("print-calibration-file-status");
const printCalibrationBuildStatus = byId("print-calibration-build-status");
const printCalibrationActivateStatus = byId("print-calibration-activate-status");
const printCalibrationFileLimit = 256 * 1024;
const printCalibrationSampleLimit = 256;
const calibrationSlicerNames = { orca: "OrcaSlicer", bambu: "Bambu Studio" };
let reviewedPrintCalibration;
let printCalibrationKey;
let printCalibrationBusy = false;

function printCalibrationPaletteMatches(profile) {
  const filaments = solveFilaments();
  return profile.filaments.length === filaments.length && filaments.every((filament, index) =>
    Object.entries(filament).every(([field, value]) =>
      JSON.stringify(value) === JSON.stringify(profile.filaments[index][field])));
}

function refreshPrintCalibration() {
  const current = activePrintCalibration;
  byId("print-calibration-current").hidden = !current;
  byId("print-calibration-current-name").textContent = current ? `Active profile: ${current.name}` : "";
  const calibratedCount = solution?.recipes.filter(({ calibrated }) => calibrated).length;
  const coverage = solution ? ` · ${calibratedCount} of ${solution.recipes.length} targets use measured recipes` : "";
  showMessage("print-calibration-active", current ? `Print calibration: ${current.name}${coverage}` : "");
  byId("difference-note").textContent = current
    ? "Measured recipes use the profile’s printed readings. Other recipes use the prediction method shown for each recipe. ΔE₀₀ is the predicted color difference."
    : activeResponseProfile
      ? "Camera-derived printed-response estimate for the recorded spools and process. Predicted ΔE₀₀ is not measured print accuracy."
      : "Uncalibrated print estimate. ΔE₀₀ is the predicted color difference. Lower values indicate closer matches.";
  const candidate = reviewedPrintCalibration?.profile;
  const matches = candidate && printCalibrationPaletteMatches(candidate);
  byId("print-calibration-palette-check").textContent = candidate && !matches
    ? "The profile’s ordered filament palette differs from the workbench palette." : "";
  if (!matches) printCalibrationConfirm.checked = false;
  printCalibrationConfirm.disabled = printCalibrationBusy || !matches || candidate === current;
  printCalibrationActivate.disabled = printCalibrationConfirm.disabled || !printCalibrationConfirm.checked || loadingModel;
  byId("print-calibration-clear").disabled = printCalibrationBusy;
  byId("print-calibration-download").disabled = printCalibrationBusy;
  byId("print-calibration-fields").disabled = printCalibrationBusy;
  printCalibrationKeyFile.disabled = printCalibrationProfileFile.disabled = printCalibrationBusy;
}

function showCalibrationFeedback(node, message, error = false) {
  node.textContent = message;
  node.classList.toggle("form-error", error);
}

async function runPrintCalibration(status, pending, work, { activating = false } = {}) {
  if (printCalibrationBusy) return;
  printCalibrationBusy = activating ? "activating" : "working";
  refreshPrintCalibration();
  showCalibrationFeedback(status, pending);
  try {
    const message = await work();
    showCalibrationFeedback(status, message || "");
  } catch (error) {
    showCalibrationFeedback(status, error.message, true);
  } finally {
    printCalibrationBusy = false;
    refreshPrintCalibration();
  }
}

async function readPrintCalibrationFile(file) {
  if (file.size > printCalibrationFileLimit) throw new Error("Choose a JSON file no larger than 256 KiB.");
  const value = JSON.parse(await file.text());
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Choose a JSON object file.");
  return value;
}

function showPrintCalibrationReview(review) {
  reviewedPrintCalibration = review;
  const { profile, evaluation } = review;
  const { context } = profile;
  const facts = (id, entries) => byId(id).replaceChildren(...entries.flatMap(([label, value]) => [
    element("dt", "", label), element("dd", "", value),
  ]));
  const median = (value) => Number.isFinite(value) ? value.toFixed(2) : "Unavailable";
  facts("print-calibration-context", [
    ["Printer", context.printer],
    ["Print process", context.process],
    ["Nozzle and layer height", `${context.nozzle_mm} mm nozzle · ${context.layer_height_mm} mm layers`],
    ["Slicer", calibrationSlicerNames[context.slicer]],
    ["Physical spool IDs", context.spool_ids.map((id, index) => `Slot ${index + 1}: ${id}`).join(" · ")],
    ["Instrument", `${profile.instrument} · CIELAB ${profile.illuminant}/${profile.observer}°`],
    ["Measured lookup recipes", `${evaluation.lookup_recipes} from ${evaluation.lookup_runs} print runs`],
  ]);
  byId("print-calibration-export-context").textContent = context.slicer === "bambu"
    ? "Bambu export uses fixed P3C, 0.4 mm nozzle and 0.20 mm Standard presets. Confirm that your recorded print settings match before using this profile for Bambu export."
    : "Orca export carries the published color settings. Choose the recorded printer, nozzle, layer height and process in OrcaSlicer before printing.";
  facts("print-calibration-evaluation", [
    ["Held-out coverage", `${evaluation.covered_holdout_samples} of ${evaluation.holdout_samples} tiles across ${evaluation.holdout_runs} print runs`],
    ["Baseline median ΔE₀₀ on covered tiles", median(evaluation.paired_baseline_median_delta_e_2000)],
    ["Lookup median ΔE₀₀ on covered tiles", median(evaluation.paired_lookup_median_delta_e_2000)],
  ]);
  const heading = byId("print-calibration-review-name");
  heading.textContent = profile.name;
  byId("print-calibration-review").hidden = false;
  printCalibrationConfirm.checked = false;
  showCalibrationFeedback(printCalibrationActivateStatus, "");
  if (printCalibrationDialog.open) heading.focus();
}

function calibrationLabel(text, control) {
  const label = element("label", "", text);
  label.append(control);
  return label;
}

function renderCalibrationReading(tileNode, tileNumber, readingNumber) {
  const fields = element("fieldset");
  fields.dataset.tileNumber = tileNumber;
  const lab = element("div", "form-grid lab-grid");
  for (const axis of ["L*", "a*", "b*"]) {
    const coordinate = element("input");
    coordinate.type = "number";
    coordinate.step = "any";
    if (axis === "L*") {
      coordinate.min = "0";
      coordinate.max = "100";
    }
    lab.append(calibrationLabel(axis, coordinate));
  }
  const usage = element("div", "form-grid");
  const role = element("select");
  role.append(new Option("Lookup", "lookup"), new Option("Holdout", "holdout"));
  role.value = readingNumber === 1 ? "lookup" : "holdout";
  const run = element("input");
  run.type = "text";
  run.placeholder = "Use the default run";
  run.maxLength = 160;
  usage.append(calibrationLabel("Role", role), calibrationLabel("Print run", run));
  fields.append(element("legend", "", `Measurement ${readingNumber}`), lab, usage);
  if (readingNumber > 1) {
    const remove = element("button", "button text-button", "Remove measurement");
    remove.type = "button";
    remove.addEventListener("click", () => {
      fields.remove();
      tileNode.querySelector(".calibration-add-reading").focus();
    });
    fields.append(remove);
  }
  return fields;
}

function openPrintCalibrationKey(key) {
  const { tiles, filaments, slicer } = key;
  if (!Object.hasOwn(calibrationSlicerNames, slicer)
    || !Array.isArray(filaments) || !filaments.length || filaments.length > (maxFilaments ?? 16)
    || !filaments.every((filament, index) => filament?.slot === index + 1 && typeof filament.name === "string")
    || !Array.isArray(tiles) || !tiles.length || tiles.length > maxSwatchCount
    || !tiles.every((tile) => Number.isInteger(tile?.number) && tile.number >= 1 && tile.number <= tiles.length
      && Array.isArray(tile.physical_slots) && tile.physical_slots.length >= 1 && tile.physical_slots.length <= maxRecipeComponents
      && tile.physical_slots.every((slot) => Number.isInteger(slot) && slot >= 1 && slot <= filaments.length)
      && Array.isArray(tile.ratios) && tile.ratios.length === tile.physical_slots.length && tile.ratios.every(Number.isFinite))
    || new Set(tiles.map(({ number }) => number)).size !== tiles.length) {
    throw new Error("Choose a Chroma swatch color key with 1 to 36 numbered tiles.");
  }
  printCalibrationKey = { slicer, filaments, tiles, print_context: key.print_context };
  byId("print-calibration-slicer").value = slicer;
  byId("print-calibration-palette-help").textContent = filaments.map(({ slot, name }) => `Slot ${slot} · ${name}`).join(" / ");
  const groups = new Map();
  for (const tile of [...tiles].sort((a, b) => a.number - b.number)) {
    const recipe = tile.physical_slots.map((slot, index) => [slot, Math.round(tile.ratios[index] * 100)])
      .sort((a, b) => a[0] - b[0]);
    const identity = JSON.stringify(recipe);
    if (!groups.has(identity)) groups.set(identity, []);
    groups.get(identity).push(tile);
  }
  printCalibrationTiles.replaceChildren(...[...groups.values()].map((group) => {
    const tile = group[0];
    const details = element("details", "calibration-tile");
    const label = /^#[0-9a-f]{6}$/i.test(tile.target_hex) ? ` · ${tile.target_hex}` : "";
    const recipe = tile.physical_slots.map((slot, index) => `Slot ${slot} · ${Math.round(tile.ratios[index] * 100)}%`);
    const add = element("button", "button secondary calibration-add-reading", "Add measurement");
    add.type = "button";
    let readingNumber = 1;
    add.addEventListener("click", () => {
      if (printCalibrationTiles.querySelectorAll("[data-tile-number]").length >= printCalibrationSampleLimit) {
        showCalibrationFeedback(printCalibrationBuildStatus, "A profile can include up to 256 measurements.", true);
        return;
      }
      const reading = renderCalibrationReading(details, tile.number, ++readingNumber);
      add.before(reading);
      reading.querySelector("input").focus();
    });
    details.append(
      element("summary", "", `Tile ${tile.number}${label}`),
      element("p", "form-help", recipe.join(" / ")),
      renderCalibrationReading(details, tile.number, readingNumber),
      add,
    );
    if (group.length > 1) {
      details.querySelector("summary").after(element("p", "form-help",
        `Tiles ${group.map(({ number }) => number).join(", ")} use the same recipe. Measure tile ${tile.number} once per print run. Use a separate print run for holdout measurements.`));
    }
    details.open = tile.number === 1;
    return details;
  }));
  printCalibrationForm.hidden = false;
  showCalibrationFeedback(printCalibrationBuildStatus, "");
}

function buildPrintCalibrationInput() {
  const textValue = (suffix) => byId(`print-calibration-${suffix}`).value.trim();
  const spoolIds = textValue("spools").split(/\r?\n/).map((id) => id.trim());
  if (spoolIds.length !== printCalibrationKey.filaments.length || spoolIds.some((id) => !id || id.length > 160)) {
    throw new Error("Enter one physical spool ID per slot, with at most 160 characters per line.");
  }
  const context = {
    printer: textValue("printer"),
    process: textValue("process"),
    nozzle_mm: byId("print-calibration-nozzle").valueAsNumber,
    layer_height_mm: byId("print-calibration-layer").valueAsNumber,
    slicer: textValue("slicer"),
    spool_ids: spoolIds,
  };
  const name = textValue("name");
  const instrument = textValue("instrument");
  if (!name || !instrument || !context.printer || !context.process) {
    throw new Error("Enter a profile name, instrument, printer and print process.");
  }
  if (!(context.nozzle_mm > 0 && context.layer_height_mm > 0)) {
    throw new Error("Enter positive nozzle diameter and layer height values.");
  }
  if (context.slicer !== printCalibrationKey.slicer) throw new Error("Select the slicer recorded in the swatch key.");

  const observations = [];
  const rolesByRun = new Map();
  for (const reading of printCalibrationTiles.querySelectorAll("[data-tile-number]")) {
    const coordinates = [...reading.querySelectorAll("input[type=number]")];
    if (coordinates.every((input) => !input.value && !input.validity.badInput)) continue;
    const lab = coordinates.map((input) => input.valueAsNumber);
    const tileNumber = Number(reading.dataset.tileNumber);
    if (!lab.every(Number.isFinite) || lab[0] < 0 || lab[0] > 100) {
      reading.closest("details").open = true;
      throw new Error(`Complete all three Lab coordinates for tile ${tileNumber}. L* must be between 0 and 100.`);
    }
    const role = reading.querySelector("select").value;
    const printRun = reading.querySelector("input[type=text]").value.trim() || textValue(`${role}-run`);
    if (!printRun) {
      reading.closest("details").open = true;
      throw new Error(`Enter a print run for tile ${tileNumber} or a default ${role} run.`);
    }
    if (rolesByRun.has(printRun) && rolesByRun.get(printRun) !== role) {
      throw new Error("Use separate print run labels for lookup and holdout measurements.");
    }
    rolesByRun.set(printRun, role);
    observations.push({ tile_number: tileNumber, lab, print_run: printRun, role });
  }
  if (!observations.some(({ role }) => role === "lookup")) throw new Error("Enter at least one lookup measurement.");
  return { name, key: printCalibrationKey, context, instrument, observations };
}

byId("print-calibration").addEventListener("click", () => {
  if (printCalibrationDialog.open) return;
  printCalibrationConfirm.checked = false;
  refreshPrintCalibration();
  printCalibrationDialog.showModal();
});
byId("print-calibration-close").addEventListener("click", () => printCalibrationDialog.close());
printCalibrationKeyFile.addEventListener("change", () => {
  const [file] = printCalibrationKeyFile.files;
  printCalibrationKeyFile.value = "";
  if (file) runPrintCalibration(printCalibrationFileStatus, "Reading the swatch color key…", async () => {
    openPrintCalibrationKey(await readPrintCalibrationFile(file));
    return `${printCalibrationKey.tiles.length} swatch tiles loaded.`;
  });
});
printCalibrationProfileFile.addEventListener("change", () => {
  const [file] = printCalibrationProfileFile.files;
  printCalibrationProfileFile.value = "";
  if (file) runPrintCalibration(printCalibrationFileStatus, "Checking the calibration profile…", async () => {
    const profile = await readPrintCalibrationFile(file);
    showPrintCalibrationReview(await postJSON("/api/calibration/inspect", profile));
    return "Profile loaded. Review the print settings before activating it.";
  });
});
printCalibrationForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!printCalibrationKey) return;
  runPrintCalibration(printCalibrationBuildStatus, "Building the calibration profile…", async () => {
    const settings = buildPrintCalibrationInput();
    if (new Blob([JSON.stringify(settings)]).size > printCalibrationFileLimit) {
      throw new Error("The color key and measurements exceed the 256 KiB request limit.");
    }
    showPrintCalibrationReview(await postJSON("/api/calibration/build", settings));
  });
});
printCalibrationConfirm.addEventListener("change", refreshPrintCalibration);
printCalibrationActivate.addEventListener("click", () => {
  const profile = reviewedPrintCalibration?.profile;
  if (!profile || !printCalibrationConfirm.checked || !printCalibrationPaletteMatches(profile) || loadingModel) return;
  if (activeResponseProfile) {
    showCalibrationFeedback(printCalibrationActivateStatus, "Clear the active printed response before activating measured-recipe calibration.", true);
    return;
  }
  runPrintCalibration(printCalibrationActivateStatus, "Applying print calibration…", async () => {
    const result = await solve({ calibration: profile, keepPreviousOnError: true });
    if (!result?.applied) throw new Error(result?.error || "The workbench changed while applying this profile. Try again.");
    const selector = byId("conversion-slicer");
    if (Object.hasOwn(conversionTargets, profile.context.slicer)) selector.value = profile.context.slicer;
    updateConversionTarget();
    printCalibrationConfirm.checked = false;
    return "Print calibration is active.";
  }, { activating: true });
});
byId("print-calibration-clear").addEventListener("click", () => {
  activePrintCalibration = undefined;
  printCalibrationConfirm.checked = false;
  showCalibrationFeedback(printCalibrationActivateStatus, "Print calibration cleared.");
  if (loadingModel) refreshPrintCalibration();
  else solve();
});
byId("print-calibration-download").addEventListener("click", () => {
  if (!reviewedPrintCalibration || printCalibrationBusy) return;
  const blob = new Blob([JSON.stringify(reviewedPrintCalibration.profile, null, 2)], { type: "application/json" });
  downloadBlob(blob, "chroma-print-calibration.json");
});

function responsePaletteMatches(profile) {
  const current = solveFilaments();
  return profile && profile.filaments.length === current.length && current.every((filament, i) =>
    Object.entries(filament).every(([key, value]) => key === "name"
      || JSON.stringify(value) === JSON.stringify(profile.filaments[i][key])));
}

function refreshResponseProfile() {
  const profile = reviewedResponseProfile;
  const matches = responsePaletteMatches(profile);
  byId("response-mode-option").disabled = !activeResponseProfile;
  showMessage("response-profile-active", activeResponseProfile
    ? `Printed response: ${activeResponseProfile.name} · camera estimates for the recorded spools and print settings` : "");
  byId("response-profile-match").textContent = !profile ? "" : matches
    ? "The recorded filament values match the current palette. Confirm the physical spools and settings below."
    : "The recorded filament values differ from the current palette. Load the recorded palette only if these are the spools you are using.";
  if (!matches) byId("response-profile-confirm").checked = false;
  byId("response-profile-confirm").disabled = !matches || responseProfileBusy;
  byId("response-profile-activate").disabled = !matches || responseProfileBusy || loadingModel || !byId("response-profile-confirm").checked;
  byId("response-profile-palette").disabled = !profile || responseProfileBusy || loadingModel || matches;
  byId("response-profile-file").disabled = responseProfileBusy;
  byId("response-profile-download").disabled = !profile || responseProfileBusy;
  byId("response-profile-clear").disabled = !activeResponseProfile || responseProfileBusy;
}

function clearResponseProfile() {
  ++solveRequest;
  activeResponseProfile = undefined;
  byId("response-profile-confirm").checked = false;
  if (byId("prediction-mode").value === "spool-response") byId("prediction-mode").value = "color-only";
  refreshResponseProfile();
}

byId("response-profile-open").addEventListener("click", () => {
  byId("response-profile-confirm").checked = false;
  refreshResponseProfile();
  byId("response-profile-dialog").showModal();
});
byId("response-profile-close").addEventListener("click", () => byId("response-profile-dialog").close());
byId("response-profile-confirm").addEventListener("change", refreshResponseProfile);
byId("response-profile-file").addEventListener("change", async () => {
  const [file] = byId("response-profile-file").files;
  byId("response-profile-file").value = "";
  if (!file || responseProfileBusy) return;
  responseProfileBusy = "inspecting";
  reviewedResponseProfile = undefined;
  byId("response-profile-review").hidden = true;
  showCalibrationFeedback(byId("response-profile-status"), "Checking the printed response profile…");
  refreshResponseProfile();
  try {
    const profile = await postJSON("/api/response-profile/inspect", await readPrintCalibrationFile(file));
    reviewedResponseProfile = profile;
    byId("response-profile-name").textContent = profile.name;
    const context = profile.context;
    byId("response-profile-facts").replaceChildren(...[
      ["Evidence", profile.evidence],
      ["Printer and process", `${context.printer} · ${context.process}`],
      ["Nozzle and layer height", `${context.nozzle_mm} mm · ${context.layer_height_mm} mm`],
      ["Slicer", calibrationSlicerNames[context.slicer]],
      ...context.spool_ids.map((spool, i) => [`Slot ${i + 1}`, `${spool} · printed estimate ${profile.response[i].hex} · strength factor ${profile.response[i].optical_factor}`]),
    ].flatMap(([label, value]) => [element("dt", "", label), element("dd", "", value)]));
    byId("response-profile-review").hidden = false;
    showCalibrationFeedback(byId("response-profile-status"), "Profile checked. It is not active yet.");
  } catch (error) {
    showCalibrationFeedback(byId("response-profile-status"), error.message, true);
  } finally {
    responseProfileBusy = false;
    refreshResponseProfile();
  }
});
byId("response-profile-palette").addEventListener("click", () => {
  if (!reviewedResponseProfile || responseProfileBusy || loadingModel) return;
  updatePalette(reviewedResponseProfile.filaments.map((filament) => ({ ...filament })));
  refreshResponseProfile();
});
byId("response-profile-activate").addEventListener("click", async () => {
  const profile = reviewedResponseProfile;
  if (!profile || responseProfileBusy || loadingModel || !responsePaletteMatches(profile) || !byId("response-profile-confirm").checked) return;
  responseProfileBusy = "activating";
  refreshResponseProfile();
  showCalibrationFeedback(byId("response-profile-status"), "Applying printed response…");
  try {
    const result = await solve({ calibration: null, responseProfile: profile, prediction: { mode: "spool-response" }, keepPreviousOnError: true });
    if (!result?.applied) throw new Error(result?.error || "The workbench changed. Review the palette and try again.");
    const selector = byId("conversion-slicer");
    if (Object.hasOwn(conversionTargets, profile.context.slicer)) selector.value = profile.context.slicer;
    updateConversionTarget();
    printCalibrationConfirm.checked = false;
    byId("response-profile-confirm").checked = false;
    showCalibrationFeedback(byId("response-profile-status"), "Printed response is active. Review the updated recipes before exporting.");
  } catch (error) {
    showCalibrationFeedback(byId("response-profile-status"), error.message, true);
  } finally {
    responseProfileBusy = false;
    refreshResponseProfile();
    refreshPrintCalibration();
  }
});
byId("response-profile-clear").addEventListener("click", () => {
  clearResponseProfile();
  if (!loadingModel) solve();
  showCalibrationFeedback(byId("response-profile-status"), "Printed response cleared.");
});
byId("response-profile-download").addEventListener("click", () => {
  if (reviewedResponseProfile) downloadBlob(new Blob([JSON.stringify(reviewedResponseProfile, null, 2)], { type: "application/json" }), "chroma-printed-response.json");
});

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
const colorWheel = window.ChromaColorWheel({
  wheel: byId("filament-color-wheel"), marker: byId("color-wheel-marker"),
  brightness: byId("filament-brightness"), valueLabel: byId("filament-brightness-value"),
  preview: byId("filament-color-preview"),
  onChange(hex) {
    hexInput.value = hex;
    hexInput.dispatchEvent(new Event("input", { bubbles: true }));
  },
});
const eyedropperButton = byId("filament-eyedropper");
let eyedropperAbort;
eyedropperButton.hidden = typeof window.EyeDropper !== "function";

function syncColorPicker() {
  colorWheel.setColor(hexInput.value);
}

eyedropperButton.addEventListener("click", async () => {
  const revision = editorRevision;
  eyedropperAbort = new AbortController();
  const capture = eyedropperAbort;
  eyedropperButton.disabled = true;
  try {
    const { sRGBHex } = await new window.EyeDropper().open({ signal: capture.signal });
    if (editor.open && revision === editorRevision && !capture.signal.aborted) {
      hexInput.value = sRGBHex.toUpperCase();
      hexInput.dispatchEvent(new Event("input", { bubbles: true }));
    }
  } catch (error) {
    if (editor.open && revision === editorRevision && error.name !== "AbortError") {
      byId("form-error").textContent = "Screen color could not be picked. Use the color selector instead.";
    }
  } finally {
    if (eyedropperAbort === capture) eyedropperButton.disabled = false;
  }
});
editor.addEventListener("close", () => eyedropperAbort?.abort());
const labInputs = [byId("lab-l"), byId("lab-a"), byId("lab-b")];
const tdInput = byId("filament-td");
const applyButton = byId("apply-filament");
const cataloguePreference = "chroma.catalogue-source";
let catalogues = {};
let editorRevision = 0;
let editorLibraryOnly = false;
const savedMeasurementsDialog = byId("saved-measurements-dialog");
const settingsDialog = byId("settings-dialog");
byId("settings-open").addEventListener("click", () => {
  settingsDialog.showModal();
  refreshCatalogueStatus();
});
byId("settings-close").addEventListener("click", () => settingsDialog.close());
settingsDialog.addEventListener("close", () => { ++catalogueStatusRequest; clearTimeout(cataloguePoll); });
for (const id of ["filament-name", "filament-brand", "filament-material"]) {
  byId(id).addEventListener("input", renderSelectedFilament);
}
let savedMeasurementsManage = false;
let savedMeasurementsRequest = 0;
let savedMeasurementsTimer;
let savedMeasurementsOffset = 0;
let savedMeasurementsEditorRevision = 0;

function scannerInputFor({ hex, td_mm }) {
  if (/^#[0-9a-f]{6}$/i.test(hex) && Number.isFinite(td_mm) && td_mm >= 0) {
    return { hex: hex.toUpperCase(), td_mm };
  }
}

async function saveMeasuredFilamentDetails(measurement, filament) {
  // Inventory and simulated readings do not belong to the local filament library.
  if (!measurement.scope_id?.startsWith("local:") || measurement.raw_data?.simulated
      || measurement.source === "simulated-td1s") return;
  const material = filament.material.trim();
  if (!material) return;
  try {
    await request(`/api/saved-measurements/${encodeURIComponent(measurement.id)}/details?overwrite=false`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ material, manufacturer: filament.manufacturer.trim() }),
    });
  } catch (error) {
    throw new Error(`The measurement is saved, but Brand and Material could not be saved. Click Save again to retry without rescanning. ${error.message}`);
  }
}

const localDetailsDialog = byId("local-details-dialog");
let localDetailsSession;
function setLocalDetailsSaving(saving) {
  for (const id of ["local-details-save", "local-details-close", "local-details-material", "local-details-brand"]) {
    byId(id).disabled = saving;
  }
}
function editLocalDetails(entry) {
  localDetailsSession = { id: entry.id };
  byId("local-details-label").textContent = entry.label;
  byId("local-details-material").value = entry.details?.material || "";
  byId("local-details-brand").value = entry.details?.manufacturer || "";
  byId("local-details-status").textContent = "";
  setLocalDetailsSaving(false);
  localDetailsDialog.showModal();
}
byId("local-details-close").addEventListener("click", () => {
  if (!localDetailsSession?.saving) localDetailsDialog.close();
});
localDetailsDialog.addEventListener("cancel", (event) => {
  if (localDetailsSession?.saving) event.preventDefault();
});
localDetailsDialog.addEventListener("close", () => { localDetailsSession = undefined; });
byId("local-details-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const session = localDetailsSession;
  if (!session || session.saving) return;
  const material = byId("local-details-material").value.trim();
  if (!material) {
    byId("local-details-status").textContent = "Enter a material such as PLA or ASA.";
    return;
  }
  session.saving = true;
  setLocalDetailsSaving(true);
  byId("local-details-status").textContent = "Saving details…";
  try {
    await request(`/api/saved-measurements/${encodeURIComponent(session.id)}/details`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ material, manufacturer: byId("local-details-brand").value.trim() }),
    });
    if (localDetailsSession !== session || !localDetailsDialog.open) return;
    localDetailsDialog.close();
    if (savedMeasurementsDialog.open) searchSavedMeasurements();
  } catch (error) {
    if (localDetailsSession === session && localDetailsDialog.open) {
      byId("local-details-status").textContent = error.message;
    }
  } finally {
    session.saving = false;
    if (localDetailsSession === session) setLocalDetailsSaving(false);
  }
});

async function searchSavedMeasurements(offset = 0) {
  const generation = ++savedMeasurementsRequest;
  const active = () => savedMeasurementsDialog.open
    && (savedMeasurementsManage || (editor.open && savedMeasurementsEditorRevision === editorRevision));
  const current = () => generation === savedMeasurementsRequest && active();
  const results = byId("saved-measurements-results");
  const status = byId("saved-measurements-status");
  const more = byId("saved-measurements-more");
  if (!offset) {
    results.replaceChildren();
    more.hidden = true;
  }
  more.disabled = true;
  status.textContent = "Loading saved readings…";
  try {
    const query = new URLSearchParams({ q: byId("saved-measurements-search").value.trim(), limit: 25, offset });
    const data = await request(`/api/saved-measurements?${query}`, { cache: "no-store" });
    if (!current()) return;
    savedMeasurementsOffset = offset + data.entries.length;
    status.textContent = data.total ? `Showing ${savedMeasurementsOffset} of ${data.total} saved readings.`
      : "No matching saved readings. Save a stable TD1S reading or a Nix printed sample first.";
    for (const entry of data.entries) {
      const button = element("button", "catalogue-option");
      button.type = "button";
      const label = element("span");
      const details = { material: "", manufacturer: "", ...entry.details };
      const date = new Date(entry.measured_at).toLocaleString();
      const td = entry.palette_values.td_mm;
      label.append(element("span", "slot-name", entry.label), element("span", "slot-detail",
        `${[details.manufacturer, details.material].filter(Boolean).join(" · ")}${details.material ? " · " : ""}${entry.sample_type === "printed_sample" ? "Printed sample" : "Raw filament"} · ${entry.palette_values.hex}${td === null ? "" : ` · TD ${td} mm`} · ${date}`));
      button.append(swatch(entry.palette_values.hex), label);
      button.addEventListener("click", () => {
        if (!active()) return;
        if (savedMeasurementsManage) {
          if (maxFilaments !== undefined && palette.length >= maxFilaments) {
            status.textContent = "The palette is full. Open a slot and choose a local filament to replace it.";
            return;
          }
          savedMeasurementsDialog.close();
          openEditor(palette.length + 1);
        }
        if (entry.sample_type === "printed_sample") {
          editorColor = { ...details };
          byId("filament-brand").value = details.manufacturer;
          byId("filament-material").value = details.material;
          tdInput.value = "";
          applyNixColor(entry.palette_values, entry.label, entry.label.slice(0, 120));
          savedMeasurementsDialog.close();
          return;
        }
        const scannerInput = entry.td1s_device_values === true ? scannerInputFor(entry.palette_values) : undefined;
        fillEditor({ ...entry.palette_values, name: entry.label.slice(0, 120), ...details,
          source: "Saved measurement", tdSource: "Saved measurement", synthetic: false, scannerSpoolLabel: entry.label, scannerInput });
        byId("save-catalogue").checked = false;
        updateEditorColorSource(details.material ? "Saved local filament details loaded. " : "Enter the material before using this filament, or save it with Edit details in Local filaments. ");
        savedMeasurementsDialog.close();
        byId("filament-material").focus();
      });
      const row = element("div", "local-filament-row");
      const remove = element("button", "button text-button destructive", "Remove");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove saved ${entry.label}, ${entry.sample_type === "printed_sample" ? "printed sample" : "raw filament"}`);
      remove.addEventListener("click", async () => {
        if (!confirm(`Remove all saved ${entry.sample_type === "printed_sample" ? "printed-sample" : "raw-filament"} readings for “${entry.label}”? Filaments already loaded in the palette will stay unchanged.`)) return;
        remove.disabled = true;
        try {
          await request(`/api/saved-measurements/${encodeURIComponent(entry.id)}`, { method: "DELETE" });
          if (active()) searchSavedMeasurements();
        } catch (error) {
          if (active()) { status.textContent = error.message; remove.disabled = false; }
        }
      });
      const edit = element("button", "button secondary", "Edit details");
      edit.type = "button";
      edit.setAttribute("aria-label", `Edit details for ${entry.label}`);
      edit.addEventListener("click", () => { if (active()) editLocalDetails(entry); });
      const actions = element("div", "local-filament-actions");
      actions.append(edit, remove);
      row.append(button, actions);
      results.append(row);
    }
    more.hidden = data.entries.length === 0 || savedMeasurementsOffset >= data.total;
    if (offset) results.children[offset]?.querySelector(".catalogue-option")?.focus();
  } catch (error) {
    if (current()) status.textContent = error.message;
  } finally {
    if (current()) more.disabled = false;
  }
}

function openLocalFilaments(manage) {
  savedMeasurementsManage = manage;
  savedMeasurementsEditorRevision = editorRevision;
  byId("saved-measurements-help").textContent = manage
    ? "Saved TD1S filament readings and Nix printed-sample measurements. Select one to add it to the palette."
    : "Select a saved filament to replace this slot, then choose Use filament.";
  byId("local-filaments-add").hidden = !manage;
  byId("saved-measurements-search").value = "";
  savedMeasurementsDialog.showModal();
  searchSavedMeasurements();
}
byId("choose-saved-measurement").addEventListener("click", () => openLocalFilaments(false));
byId("local-filaments-open").addEventListener("click", () => openLocalFilaments(true));
byId("local-filaments-add").addEventListener("click", () => {
  savedMeasurementsDialog.close();
  openEditor(null, true);
  fillEditor({ name: "", manufacturer: "", material: "PLA", hex: "#FFFFFF" });
  byId("catalogue-picker").open = false;
  updateEditorColorSource("Name the physical filament, then choose Measure filament. Saving the measurement adds it to Local filaments.");
});
byId("saved-measurements-search").addEventListener("input", () => {
  ++savedMeasurementsRequest;
  clearTimeout(savedMeasurementsTimer);
  byId("saved-measurements-more").hidden = true;
  byId("saved-measurements-results").replaceChildren();
  savedMeasurementsTimer = setTimeout(() => searchSavedMeasurements(), 180);
});
byId("saved-measurements-more").addEventListener("click", () => searchSavedMeasurements(savedMeasurementsOffset));
byId("saved-measurements-close").addEventListener("click", () => savedMeasurementsDialog.close());
savedMeasurementsDialog.addEventListener("close", () => {
  if (localDetailsDialog.open) localDetailsDialog.close();
  ++savedMeasurementsRequest;
  clearTimeout(savedMeasurementsTimer);
});

function updateCatalogueCredit() {
  const source = catalogues[catalogueDatabase.value];
  const link = byId("catalogue-credit-link");
  link.href = source.url;
  link.textContent = source.name;
  byId("catalogue-description").textContent = ` · ${source.description}`;
  byId("catalogue-credit").hidden = false;
}

function fillEditor(filament) {
  const tdSource = filament.tdSource ?? (filament.inventory && !filament.inventory.local_measurement_id ? "Spoolman optical field" : filament.source);
  editorColor = { ...filament, tdSource };
  byId("save-catalogue").disabled = Boolean(filament.simulated);
  if (filament.simulated) byId("save-catalogue").checked = false;
  byId("filament-name").value = filament.name ?? "";
  byId("filament-brand").value = filament.manufacturer ?? "";
  byId("filament-material").value = filament.material ?? "PLA";
  eyedropperAbort?.abort();
  hexInput.value = filament.hex ?? "";
  colorWheel.setColor(hexInput.value);
  labInputs.forEach((input, index) => { input.value = filament.lab?.[index] ?? ""; });
  tdInput.value = filament.td_mm ?? "";
  showMessage("editor-td-source", tdDetails(editorColor));
  byId("form-error").textContent = "";
  const inventoryDetail = byId("editor-inventory");
  inventoryDetail.hidden = !filament.inventory;
  inventoryDetail.replaceChildren();
  if (filament.inventory) inventoryDetail.append(inventoryDetails(filament.inventory));
  updateEditorColorSource();
  renderSelectedFilament();
}

function applyNixColor(values, label, name = byId("filament-name").value) {
  const td = tdInput.value === "" ? null : Number(tdInput.value);
  const inventory = editorColor.inventory ? { ...editorColor.inventory } : undefined;
  if (inventory) {
    delete inventory.local_measurement_id;
    inventory.palette_values = { ...values, td_mm: td };
    inventory.color_source = "Nix printed sample, saved locally";
  }
  fillEditor({ ...editorColor, ...values, name,
    manufacturer: byId("filament-brand").value, material: byId("filament-material").value,
    td_mm: td, tdSource: editorColor.tdSource, inventory,
    source: "Nix printed-sample measurement", synthetic: false, scannerInput: undefined,
    scannerSpoolLabel: label });
  byId("save-catalogue").checked = false;
  updateEditorColorSource(editorLibraryOnly ? "Saved to Local filaments. You can close this window. " : "Printed color saved locally. Use filament to update the palette. ");
}

function updateEditorColorSource(message = "") {
  const status = byId("editor-color-source");
  if (editorColor.inventory && !/^#[0-9a-f]{6}$/i.test(hexInput.value)) {
    status.textContent = "No usable color. Measure this spool or enter a hex color before using it.";
    return;
  }
  const entered = labInputs.filter((input) => input.value !== "").length;
  let prediction = "Predictions will use a hex estimate.";
  if (entered && entered < labInputs.length) {
    prediction = "Complete all three CIELAB fields to use measurements.";
  } else if (byId("prediction-mode").value === "td1s-sidewall") {
    prediction = "TD1S sidewall prediction uses scanner hex and TD.";
  } else if (entered) {
    prediction = editorColor.lab_provenance === "derived" ? "Predictions will use Lab derived from hex." : "Predictions will use measured CIELAB.";
  }
  status.textContent = `${colorSource(editorColor)}. ${message}${prediction}`;
}

function openEditor(slot, libraryOnly = false) {
  editorLibraryOnly = libraryOnly;
  if (byId("nix-filament-dialog").open) byId("nix-filament-dialog").close();
  if (savedMeasurementsDialog.open) savedMeasurementsDialog.close();
  if (scannerDialog.open) closeScanner();
  if (inventoryPicker.open) closeInventoryPicker();
  ++editorRevision;
  editSlot = slot;
  form.reset();
  const filament = palette.find((entry) => entry.slot === slot);
  const extraCount = palette.filter(({ optional }) => optional === "extra").length;
  fillEditor(filament ?? extraFilamentSuggestions[extraCount] ?? {});
  byId("edit-heading").textContent = libraryOnly ? "Add local filament" : `${filament ? "Edit" : "Add"} filament · Slot ${slot}`;
  applyButton.hidden = libraryOnly;
  byId("remove-slot").hidden = libraryOnly || !filament;
  byId("remove-slot").disabled = palette.length <= 1;
  byId("remove-slot").title = palette.length <= 1 ? "Keep at least one filament in the palette." : "";
  applyButton.disabled = false;
  byId("close-dialog").disabled = false;
  for (const input of [searchInput, brandInput, typeInput]) input.value = "";
  editor.showModal();
  byId("catalogue-picker").open = !filament;
  byId("filament-name").focus();
  byId("catalogue-download").hidden = true;
  refreshCatalogueStatus();
  searchCatalogue();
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
  const current = () => generation === catalogueStatusRequest && (settingsDialog.open || editor.open);
  const source = catalogueDatabase.value;
  if (!source) return;
  const query = new URLSearchParams({ source });
  const name = catalogues[source].name;
  byId("catalogue-status-retry").hidden = true;
  let startError = "";
  if (sync) {
    catalogueSync.disabled = true;
    byId("catalogue-download-button").disabled = true;
    byId("catalogue-download-status").textContent = "Starting catalogue download…";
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
    byId("catalogue-download").hidden = count > 0 && !syncing && !startError && !error;
    byId("catalogue-download-status").textContent = details.join(" ");
    byId("catalogue-download-button").hidden = !canSync;
    byId("catalogue-download-button").disabled = syncing;
    byId("catalogue-download-button").textContent = syncing ? "Downloading…" : "Download catalogue";
    if (syncing) {
      cataloguePoll = setTimeout(() => refreshCatalogueStatus(false, true), 1000);
    } else if (editor.open && (refreshResults || (count > 0 && catalogueResults.childElementCount === 0))) {
      clearTimeout(catalogueTimer);
      searchCatalogue();
    }
  } catch (error) {
    if (!current()) return;
    catalogueSource.textContent = `Could not check the catalogue download. ${startError || error.message}`;
    catalogueSync.disabled = false;
    byId("catalogue-download").hidden = false;
    byId("catalogue-download-status").textContent = catalogueSource.textContent;
    byId("catalogue-download-button").hidden = true;
    byId("catalogue-status-retry").hidden = false;
    if (refreshResults) cataloguePoll = setTimeout(() => refreshCatalogueStatus(false, true), 3000);
  }
}

hexInput.addEventListener("input", () => {
  syncColorPicker();
  if (hexInput.value.toUpperCase() === (editorColor.hex ?? "").toUpperCase()) return;
  const hadLab = labInputs.some((input) => input.value !== "");
  labInputs.forEach((input) => { input.value = ""; });
  editorColor = { ...editorColor, hex: hexInput.value, lab: null, lab_provenance: null, synthetic: false, source: undefined, scannerInput: undefined };
  updateEditorColorSource(hadLab ? "CIELAB values cleared. " : "");
});
for (const input of labInputs) {
  input.addEventListener("input", () => {
    editorColor = { ...editorColor, lab_provenance: null, synthetic: false, source: undefined, scannerInput: undefined };
    updateEditorColorSource();
  });
}
tdInput.addEventListener("input", () => {
  const td = Number.isFinite(tdInput.valueAsNumber) ? tdInput.valueAsNumber : null;
  if (td === editorColor.td_mm) return;
  editorColor = { ...editorColor, td_mm: td, tdSource: td === null ? undefined : "Manual entry", scannerInput: undefined };
  showMessage("editor-td-source", tdDetails(editorColor));
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (editorLibraryOnly) return;
  const values = labInputs.map(({ value }) => value);
  const hasLab = values.some(Boolean);
  const errorNode = byId("form-error");
  const td = tdInput.value === "" ? null : tdInput.valueAsNumber;
  if (tdInput.validity.badInput || (td !== null && (!Number.isFinite(td) || td < 0))) {
    errorNode.textContent = "Enter a finite, nonnegative TD in mm or leave it blank.";
    return;
  }
  const filament = {
    name: byId("filament-name").value.trim(),
    manufacturer: byId("filament-brand").value.trim(),
    material: byId("filament-material").value.trim(),
    hex: hexInput.value.toUpperCase(),
    lab: hasLab ? values.map(Number) : null,
    lab_provenance: hasLab ? (editorColor.lab_provenance || "measured") : null,
    td_mm: td,
    ...(editorColor.simulated ? { simulated: true } : {}),
  };
  if (!filament.name || !filament.material || (hasLab && !values.every(Boolean))) {
    errorNode.textContent = "Enter a name and material, and complete all three measured Lab fields if used.";
    return;
  }
  const slot = editSlot;
  const { synthetic, source, tdSource, scannerSpoolLabel, inventory, printer_slot: printerSlot, scannerInput } = editorColor;
  if (byId("save-catalogue").checked) {
    const busyButtons = [applyButton, byId("close-dialog"), byId("remove-slot"), byId("measure-filament"), byId("choose-inventory"), byId("choose-rfid"), byId("choose-saved-measurement")];
    busyButtons.forEach((button) => { button.disabled = true; });
    try {
      const query = new URLSearchParams({ source: catalogueDatabase.value });
      await postJSON(`/api/filaments?${query}`, { ...filament, manufacturer: filament.manufacturer || "Unspecified" });
    } catch (error) {
      errorNode.textContent = `${error.message} Clear the save checkbox to use this filament in the palette.`;
      return;
    } finally {
      busyButtons.forEach((button) => { button.disabled = false; });
      byId("remove-slot").disabled = palette.length <= 1;
    }
  }
  const previous = palette.find((entry) => entry.slot === slot);
  const updated = { ...filament, type: editorColor.type, slot, synthetic, source, tdSource, scannerSpoolLabel, inventory, printer_slot: printerSlot, scannerInput, optional: previous ? previous.optional : "extra" };
  updatePalette(previous ? palette.map((entry) => entry.slot === slot ? updated : entry) : [...palette, updated]);
  editor.close();
  byId("palette-slots").children[slot - 1]?.querySelector(".slot")?.focus();
});
editor.addEventListener("cancel", (event) => { if (applyButton.disabled) event.preventDefault(); });
editor.addEventListener("close", () => {
  if (!editor.open && byId("nix-filament-dialog").open) byId("nix-filament-dialog").close();
  if (!editor.open && savedMeasurementsDialog.open) savedMeasurementsDialog.close();
  if (!editor.open && scannerDialog.open) closeScanner();
  if (!editor.open && inventoryPicker.open) closeInventoryPicker();
  ++catalogueRequest;
  ++catalogueStatusRequest;
  clearTimeout(catalogueTimer);
  clearTimeout(cataloguePoll);
});
byId("close-dialog").addEventListener("click", () => editor.close());
byId("remove-slot").addEventListener("click", () => {
  if (editorLibraryOnly || palette.length <= 1) return;
  updatePalette(palette.filter(({ slot }) => slot !== editSlot));
  editor.close();
  byId("palette-slots").children[Math.min(editSlot, palette.length) - 1]?.querySelector(".slot")?.focus();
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
byId("catalogue-download-button").addEventListener("click", () => refreshCatalogueStatus(true, true));
byId("catalogue-status-retry").addEventListener("click", () => refreshCatalogueStatus(false, true));
catalogueDatabase.addEventListener("change", () => {
  closePaletteAdvisor();
  updatePaletteAdvisorAvailability();
  try { localStorage.setItem(cataloguePreference, catalogueDatabase.value); } catch { /* Storage is optional. */ }
  clearTimeout(catalogueTimer);
  catalogueSync.hidden = true;
  catalogueSource.textContent = "Checking catalogue download status…";
  updateCatalogueCredit();
  if (editor.open) searchCatalogue();
  refreshCatalogueStatus();
});

const paletteAdvisorButton = byId("palette-advisor");
const paletteAdvisorDialog = byId("palette-advisor-dialog");
const paletteAdvisorStatus = byId("palette-advisor-status");
const paletteAdvisorBaseline = byId("palette-advisor-baseline");
const paletteAdvisorWarnings = byId("palette-advisor-warnings");
const paletteAdvisorResults = byId("palette-advisor-results");
let paletteAdvisorSession;

function updatePaletteAdvisorAvailability() {
  const full = maxFilaments !== undefined && palette.length >= maxFilaments;
  const mixed = paletteUsesMixedMaterials();
  const td = resolvedPredictionMode() !== "color-only";
  paletteAdvisorButton.disabled = !maxFilaments || !solution?.recipes.length || loadingModel
    || !catalogueDatabase.value || full || mixed || td;
  showMessage("palette-advisor-availability", td ? "Extra-color suggestions currently require color-only prediction." : full
    ? `Remove a filament to compare another color. Chroma supports ${maxFilaments} slots.`
    : mixed ? "Use one material throughout the palette to compare extra colors." : "");
}

function closePaletteAdvisor() {
  paletteAdvisorSession = undefined;
  if (paletteAdvisorDialog.open) paletteAdvisorDialog.close();
}

function paletteAdvisorIsCurrent(session) {
  return session === paletteAdvisorSession && paletteAdvisorDialog.open && !paletteAdvisorButton.disabled
    && session.solve === solveRequest && session.model === modelRequest
    && session.source === catalogueDatabase.value && session.slicer === byId("conversion-slicer").value;
}

function renderAdvisorMetrics(node, baseline, after, weighting) {
  const meanLabel = weighting === "surface_area" ? "Area-weighted mean ΔE₀₀" : "Mean ΔE₀₀";
  node.replaceChildren(...[
    [meanLabel, "weighted_mean_delta_e"],
    ["Worst ΔE₀₀", "worst_delta_e"],
  ].flatMap(([label, key]) => [
    element("dt", "", after ? label : `Current ${label[0].toLowerCase()}${label.slice(1)}`),
    element("dd", "", after ? `${baseline[key].toFixed(2)} → ${after[key].toFixed(2)}` : baseline[key].toFixed(2)),
  ]));
}

function renderPaletteAdvice(session, report) {
  const { baseline, catalogue_matches: matches, scanned, eligible, evaluated, shortlist_limit: limit, weighting, results, warnings } = report;
  const counts = `${scanned.toLocaleString()} of ${matches.toLocaleString()} matching entries scanned · ${evaluated.toLocaleString()} of ${eligible.toLocaleString()} eligible colors compared (shortlist limit ${limit.toLocaleString()})`;
  paletteAdvisorStatus.textContent = results.length ? counts : `No predicted improvement in the shortlist. ${counts}`;
  renderAdvisorMetrics(paletteAdvisorBaseline, baseline, null, weighting);
  paletteAdvisorBaseline.hidden = false;
  const notes = [...warnings];
  if (recipeOverrides.size) notes.push("The comparison keeps manual recipes fixed. Adding a filament resets manual recipes.");
  paletteAdvisorWarnings.replaceChildren(...notes.map((warning) => element("li", "", warning)));
  paletteAdvisorWarnings.hidden = !notes.length;
  const sourceName = catalogues[session.source].name;
  for (const { filament, after, origin } of results) {
    const source = origin === "manual" ? "Local catalogue" : sourceName;
    const provenance = filament.lab_provenance === "measured" ? "Measured CIELAB"
      : filament.lab_provenance === "derived" ? "Lab derived from hex" : "Hex estimate";
    const details = element("div");
    const description = [filament.manufacturer, filament.material, filament.hex, provenance, source].filter(Boolean).join(" · ");
    details.append(element("h3", "", filament.name), element("p", "slot-detail", description));
    const head = element("div", "advisor-option-head");
    head.append(swatch(filament.hex), details);
    const metrics = element("dl", "advisor-metrics");
    renderAdvisorMetrics(metrics, baseline, after, weighting);
    const add = element("button", "button secondary", "Add to palette");
    add.type = "button";
    add.setAttribute("aria-label", `Add to palette: ${filament.name}`);
    add.addEventListener("click", () => {
      if (!paletteAdvisorIsCurrent(session)) return;
      const slotIndex = palette.length;
      closePaletteAdvisor();
      updatePalette([...palette, { ...filament, source, optional: "extra" }]);
      byId("palette-slots").children[slotIndex]?.querySelector(".slot")?.focus();
    });
    const option = element("article", "advisor-option");
    option.append(head, metrics, add);
    paletteAdvisorResults.append(option);
  }
}

paletteAdvisorButton.addEventListener("click", async () => {
  if (paletteAdvisorButton.disabled || paletteAdvisorDialog.open) return;
  const source = catalogueDatabase.value;
  const session = { source, solve: solveRequest, model: modelRequest, slicer: byId("conversion-slicer").value };
  const settings = { ...solveSettings(), source, areas: scene.targets.map(({ area }) => area) };
  paletteAdvisorSession = session;
  byId("palette-advisor-source").textContent = `Cached filament database: ${catalogues[source].name} · ${palette[0].material}`;
  paletteAdvisorStatus.classList.remove("form-error");
  paletteAdvisorStatus.textContent = "Comparing catalogue colors…";
  paletteAdvisorBaseline.hidden = paletteAdvisorWarnings.hidden = true;
  paletteAdvisorResults.replaceChildren();
  paletteAdvisorDialog.showModal();
  try {
    const report = await postJSON("/api/advisor", settings);
    if (paletteAdvisorIsCurrent(session)) renderPaletteAdvice(session, report);
  } catch (error) {
    if (!paletteAdvisorIsCurrent(session)) return;
    paletteAdvisorStatus.classList.add("form-error");
    paletteAdvisorStatus.textContent = error.message;
  }
});
byId("palette-advisor-close").addEventListener("click", closePaletteAdvisor);
paletteAdvisorDialog.addEventListener("close", () => {
  if (!paletteAdvisorDialog.open) paletteAdvisorSession = undefined;
});

const inventorySettings = byId("inventory-settings-dialog");
const inventorySettingsForm = byId("inventory-settings-form");
const inventorySettingsClose = byId("inventory-settings-close");
const inventoryUrl = byId("inventory-url");
const inventoryToken = byId("inventory-token");
const inventoryClearToken = byId("inventory-clear-token");
const inventoryTest = byId("inventory-test");
const inventorySave = byId("inventory-save");
const inventorySettingsPath = "/api/inventory/settings";
let inventorySettingsSession;

function showInventoryConnection(message, error = false) {
  const status = byId("inventory-connection");
  status.textContent = message;
  status.classList.toggle("form-error", error);
}

function updateInventorySettingsControls(session) {
  const saving = session.pending?.save === true;
  const locked = !session.ready || saving;
  inventoryUrl.disabled = locked;
  inventoryToken.disabled = locked || inventoryClearToken.checked;
  inventoryClearToken.disabled = locked;
  inventoryTest.disabled = inventorySave.disabled = locked || Boolean(session.pending);
  inventorySettingsClose.disabled = saving;
}

function fillInventorySettings({ url, auth_configured: authConfigured }) {
  inventoryUrl.value = url;
  inventoryToken.value = "";
  inventoryToken.placeholder = authConfigured ? "Token configured" : "";
  inventoryClearToken.checked = false;
  byId("inventory-clear-token-option").hidden = !authConfigured;
  byId("inventory-token-help").textContent = authConfigured
    ? "Leave blank to keep the token for the same server. Enter a replacement to use a token with a different server."
    : "Enter a token if your Spoolman server requires bearer authentication.";
}

async function openInventorySettings() {
  if (inventorySettings.open) return;
  const session = { ready: false, pending: null };
  inventorySettingsSession = session;
  fillInventorySettings({ url: "", auth_configured: false });
  updateInventorySettingsControls(session);
  showInventoryConnection("Loading Spoolman settings…");
  inventorySettings.showModal();
  const current = () => inventorySettings.open && session === inventorySettingsSession;
  try {
    const settings = await request(inventorySettingsPath, { cache: "no-store" });
    if (!current()) return;
    fillInventorySettings(settings);
    session.ready = true;
    const summary = !settings.url ? "Spoolman is unconfigured." : settings.source === "environment"
      ? "Using Spoolman settings from the server environment." : "Using saved Spoolman settings.";
    showInventoryConnection(settings.message || summary);
  } catch (error) {
    if (current()) showInventoryConnection(`Could not load Spoolman settings. ${error.message}`, true);
  } finally {
    if (current()) {
      updateInventorySettingsControls(session);
      if (session.ready && document.activeElement === inventorySettingsClose) inventoryUrl.focus();
    }
  }
}

async function submitInventorySettings(save) {
  const session = inventorySettingsSession;
  if (!inventorySettings.open || !session?.ready || session.pending || !inventorySettingsForm.reportValidity()) return;
  const clearToken = inventoryClearToken.checked;
  const draft = {
    url: inventoryUrl.value.trim(),
    token: clearToken ? null : inventoryToken.value || null,
    clear_token: clearToken,
  };
  const pending = { save };
  session.pending = pending;
  const current = () => inventorySettings.open && session === inventorySettingsSession && session.pending === pending;
  const action = save ? inventorySave : inventoryTest;
  const hadFocus = document.activeElement === action;
  updateInventorySettingsControls(session);
  showInventoryConnection(save ? "Saving Spoolman settings…" : "Checking Spoolman connection…");
  try {
    const result = await request(save ? inventorySettingsPath : `${inventorySettingsPath}/test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      body: JSON.stringify(draft),
    });
    if (!current()) return;
    if (save) {
      fillInventorySettings(result);
      showInventoryConnection(result.message || (result.url ? "Spoolman settings saved." : "Spoolman disconnected."));
    } else {
      const { configured, available, auth_configured: authConfigured, message } = result;
      const summary = configured ? "Spoolman is offline." : "Spoolman is unconfigured.";
      const auth = authConfigured ? "Server authentication configured." : "";
      const details = available ? [message || "Connected to Spoolman.", auth] : [summary, message, auth];
      showInventoryConnection(details.filter(Boolean).join(" "), !available);
    }
  } catch (error) {
    if (!current()) return;
    const operation = save ? "save Spoolman settings" : "check Spoolman connection";
    showInventoryConnection(`Could not ${operation}. ${error.message}`, true);
  } finally {
    if (current()) {
      session.pending = null;
      updateInventorySettingsControls(session);
      if (hadFocus && document.activeElement === document.body) action.focus();
    }
  }
}

byId("inventory-settings").addEventListener("click", openInventorySettings);
inventorySettingsClose.addEventListener("click", () => {
  if (!inventorySettingsSession?.pending?.save) inventorySettings.close();
});
inventorySettings.addEventListener("cancel", (event) => {
  if (inventorySettingsSession?.pending?.save) event.preventDefault();
});
inventorySettings.addEventListener("close", () => {
  if (inventorySettings.open) return;
  inventorySettingsSession = undefined;
  inventorySettingsForm.reset();
});
inventorySettingsForm.addEventListener("input", () => {
  const session = inventorySettingsSession;
  if (!session?.ready || session.pending?.save) return;
  session.pending = null;
  updateInventorySettingsControls(session);
  showInventoryConnection("");
});
inventorySettingsForm.addEventListener("submit", (event) => {
  event.preventDefault();
  submitInventorySettings(true);
});
inventoryTest.addEventListener("click", () => submitInventorySettings(false));

const inventoryPicker = byId("inventory-picker");
const inventoryInputs = [byId("inventory-search"), byId("inventory-brand"), byId("inventory-material")];
const inventoryResults = byId("inventory-results");
const inventoryMore = byId("inventory-more");
let inventorySession;

function inventoryDetails(spool) {
  const details = document.createDocumentFragment();
  const identity = `Spool #${spool.spool_id} · Filament #${spool.filament_id}`;
  const weight = Number.isFinite(spool.remaining_weight_g) ? `${spool.remaining_weight_g.toLocaleString()} g remaining` : "Remaining weight unknown";
  const values = spool.palette_values;
  const colors = [
    spool.catalog_hex && `Spoolman catalogue ${spool.catalog_hex}`,
    spool.measured_hex && `Spoolman ${spool.measured_hex_scope} optical hex ${spool.measured_hex}`,
    Number.isFinite(spool.td_mm) && `Spoolman ${spool.td_scope} optical TD ${spool.td_mm.toLocaleString()} mm`,
  ];
  details.append(element("span", "slot-name", spool.name || "Unnamed filament"));
  details.append(element("span", "slot-detail", [spool.manufacturer, spool.material, identity, weight].filter(Boolean).join(" · ")));
  if (colors.some(Boolean)) details.append(element("span", "slot-detail", colors.filter(Boolean).join(" · ")));
  if (values && spool.local_measurement_id) {
    const local = [spool.color_source, values.hex, Number.isFinite(values.td_mm) && `TD ${values.td_mm.toLocaleString()} mm`];
    details.append(element("span", "slot-detail", local.filter(Boolean).join(" · ")));
  }
  if (spool.warnings?.length) details.append(element("span", "inventory-warning", spool.warnings.join(" ")));
  return details;
}

function inventorySessionIsCurrent(session) {
  return session && session === inventorySession && inventoryPicker.open && editor.open && session.revision === editorRevision && session.slot === editSlot;
}

function abandonInventoryPicker() {
  clearTimeout(inventorySession?.timer);
  inventorySession = undefined;
}

function closeInventoryPicker() {
  abandonInventoryPicker();
  inventoryPicker.close();
}

async function chooseInventorySpool(session, spool) {
  if (!inventorySessionIsCurrent(session)) return;
  const { spool_id: spoolId, spool_scope_id: scopeId } = spool;
  const generation = ++session.selectionRequest;
  const current = () => inventorySessionIsCurrent(session) && generation === session.selectionRequest;
  const status = byId("inventory-selection");
  status.classList.remove("form-error");
  status.textContent = `Checking spool #${spoolId}…`;
  try {
    const inventory = await request(`/api/inventory/spools/${encodeURIComponent(spoolId)}`, { cache: "no-store" });
    if (!current()) return;
    if (inventory.spool_scope_id !== scopeId) throw new Error("Spoolman inventory changed. Search again to select this spool.");
    const { name, manufacturer, material, palette_values: values, color_source: source } = inventory;
    fillEditor({ name, manufacturer, material: material ?? "", ...values, source, inventory });
    byId("save-catalogue").checked = false;
    closeInventoryPicker();
    byId(values ? "filament-name" : "filament-hex").focus();
  } catch (error) {
    if (!current()) return;
    status.textContent = `Could not load spool #${spoolId}. ${error.message}`;
    status.classList.add("form-error");
  }
}

async function searchInventory(session, offset = 0) {
  if (!inventorySessionIsCurrent(session)) return;
  const generation = ++session.searchRequest;
  const current = () => inventorySessionIsCurrent(session) && generation === session.searchRequest;
  const status = byId("inventory-results-status");
  const focusNewResult = offset > 0 && document.activeElement === inventoryMore;
  inventoryMore.disabled = true;
  status.classList.remove("form-error");
  status.textContent = offset ? "Loading more spools…" : "Searching Spoolman…";
  const [q, brand, material] = inventoryInputs.map(({ value }) => value.trim());
  const query = new URLSearchParams({ q, brand, material, limit: 25, offset });
  try {
    const { spools, total, has_more: hasMore } = await request(`/api/inventory/spools?${query}`, { cache: "no-store" });
    if (!current()) return;
    session.offset = offset + spools.length;
    const count = session.offset.toLocaleString();
    status.textContent = !session.offset ? "No matching spools." : Number.isFinite(total)
      ? `Showing ${count} of ${total.toLocaleString()} spools.` : `Showing ${count} spools.`;
    for (const spool of spools) {
      const button = element("button", "catalogue-option");
      button.type = "button";
      const color = swatch(spool.palette_values?.hex);
      const label = element("span");
      label.append(inventoryDetails(spool));
      if (!spool.palette_values) {
        color.classList.add("inventory-unknown-color");
        label.append(element("span", "inventory-warning", "No usable color. Select for measurement."));
      }
      button.append(color, label);
      button.addEventListener("click", () => chooseInventorySpool(session, spool));
      inventoryResults.append(button);
    }
    inventoryMore.hidden = !hasMore || spools.length === 0;
    if (focusNewResult && [document.body, inventoryMore].includes(document.activeElement)) inventoryResults.children[offset]?.focus();
  } catch (error) {
    if (!current()) return;
    status.textContent = `Could not load Spoolman inventory. ${error.message}`;
    status.classList.add("form-error");
  } finally {
    if (current()) inventoryMore.disabled = false;
  }
}

function resetInventoryResults(session) {
  ++session.searchRequest;
  ++session.selectionRequest;
  clearTimeout(session.timer);
  inventoryResults.replaceChildren();
  inventoryResults.scrollTop = 0;
  inventoryMore.hidden = true;
  byId("inventory-selection").textContent = "";
}

byId("choose-inventory").addEventListener("click", () => {
  const session = { revision: editorRevision, slot: editSlot, offset: 0, searchRequest: 0, selectionRequest: 0 };
  inventorySession = session;
  for (const input of inventoryInputs) input.value = "";
  resetInventoryResults(session);
  inventoryPicker.showModal();
  searchInventory(session);
});
for (const input of inventoryInputs) {
  input.addEventListener("input", () => {
    const session = inventorySession;
    if (!inventorySessionIsCurrent(session)) return;
    resetInventoryResults(session);
    byId("inventory-results-status").textContent = "Searching Spoolman…";
    session.timer = setTimeout(() => searchInventory(session), 180);
  });
}
inventoryMore.addEventListener("click", () => {
  if (inventorySession) searchInventory(inventorySession, inventorySession.offset);
});
byId("inventory-picker-close").addEventListener("click", closeInventoryPicker);
inventoryPicker.addEventListener("close", () => { if (!inventoryPicker.open) abandonInventoryPicker(); });

const hardwareDialog = byId("hardware-dialog");
const scannerDialog = byId("scanner-dialog");
const scannerForm = byId("scanner-form");
const scannerSpool = byId("scanner-spool");
const scannerInventorySpool = byId("scanner-inventory-spool");
const scannerDevice = byId("scanner-device");
const scannerRefresh = byId("scanner-refresh");
const scannerStart = byId("scanner-start");
const scannerSave = byId("scanner-save");
const scannerApplyValues = byId("scanner-apply-values");
let scannerDiscovery = 0;
let hardwareScannerDeviceId = "";
let scannerSession;

async function discoverScanners(prefix) {
  const generation = ++scannerDiscovery;
  const dialog = byId(`${prefix}-dialog`);
  const select = byId(`${prefix}-device`);
  const refresh = byId(`${prefix}-refresh`);
  const status = byId(`${prefix}-status`);
  const current = () => generation === scannerDiscovery && dialog.open;
  const measuring = prefix === "scanner";
  const placeholder = element("option", "", measuring ? "Saved TD1S unavailable" : "Select a scanner");
  placeholder.value = "";
  select.replaceChildren(placeholder);
  select.disabled = true;
  refresh.disabled = true;
  refresh.dataset.loading = "true";
  status.textContent = "Looking for scanners…";
  if (measuring) scannerStart.disabled = true;
  try {
    const { available, devices, simulated, message } = await request("/api/scanner", { cache: "no-store" });
    if (!current()) return;
    const selected = measuring ? scannerSession?.deviceId : hardwareScannerDeviceId;
    if (available) {
      for (const device of devices) {
        if (measuring && device.id !== selected) continue;
        const option = element("option", "", device.label);
        option.value = device.id;
        select.append(option);
      }
    }
    const detected = select.options.length > 1;
    if ([...select.options].some(option => option.value === selected) && selected) select.value = selected;
    else if (!measuring && select.options.length === 2) select.selectedIndex = 1;
    if (!measuring) {
      select.disabled = !detected;
      hardwareScannerDeviceId = select.value;
    }
    const connection = measuring && !select.value
      ? "Selected TD1S is unavailable. Reconnect it or select a device in Hardware."
      : detected ? "TD1S scanner detected." : (message || "No TD1S scanner detected.");
    status.textContent = simulated ? `${connection} Simulation uses sample readings.` : connection;
  } catch (error) {
    if (current()) status.textContent = error.message;
  } finally {
    if (current()) {
      delete refresh.dataset.loading;
      refresh.disabled = false;
      if (measuring) renderScanner(scannerSession);
      document.dispatchEvent(new Event("scanner-devices-updated"));
    }
  }
}

function scannerSessionIsCurrent(session) {
  return session && scannerSession === session && scannerDialog.open && editor.open && session.revision === editorRevision && session.slot === editSlot;
}

function scannerColor(hex) {
  return /^#[0-9a-f]{6}$/i.test(hex) ? [swatch(hex), element("span", "hex", hex)] : [element("span", "", "No hex color")];
}

function renderReferenceCheck(session, result, busy) {
  const fields = [byId("reference-label"), byId("reference-hex"), byId("reference-td")];
  if (!session.referenceInitialized) {
    session.referenceInitialized = true;
    session.referenceGeneration = 0;
    fields.forEach((input) => { input.value = ""; });
    byId("scanner-reference").open = false;
  }
  const captureId = session.capture?.snapshot.id;
  if (captureId !== session.referenceCaptureId) {
    session.referenceCaptureId = captureId;
    ++session.referenceGeneration;
    session.referenceReport = null;
    session.referencePending = false;
    byId("reference-status").textContent = "";
  }
  fields.forEach((input) => { input.disabled = !result || busy; });
  byId("reference-check").disabled = !result || busy || session.referencePending;
  byId("reference-download").disabled = !session.referenceReport || busy;
  const list = byId("reference-results");
  list.hidden = !session.referenceReport;
  list.replaceChildren();
  if (!session.referenceReport) return;
  const report = session.referenceReport;
  const number = (value, unit = "") => Number.isFinite(value) ? `${value.toFixed(3)}${unit}` : "No reference supplied";
  const rows = [
    ["Reading type", report.simulated ? "Simulation" : "Device capture"],
    ["Repeatability", `${report.observed.stability} · ${report.observed.sample_count} readings`],
    ["TD range", `${number(report.repeatability.td_min_mm)}–${number(report.repeatability.td_max_mm, " mm")}`],
    ["Largest RGB channel spread", `${report.repeatability.rgb_max_channel_span} / 255`],
    ["TD difference (observed − reference)", number(report.comparison.td_difference_mm, " mm")],
    ["Relative TD difference", report.reference.td_mm === 0 ? "Undefined for a zero reference" : number(report.comparison.td_difference_percent, "%")],
    ["Color difference (ΔE2000 from hex)", number(report.comparison.delta_e_2000)],
  ];
  for (const [label, value] of rows) list.append(element("dt", "", label), element("dd", "", value));
}

function inlineSpoolMatchesEditor(session) {
  const scope = session.inventory?.spool_scope_id;
  return !session.inline || Boolean(scope && scope === session.capture?.snapshot.inventory_spool?.spool_scope_id);
}

function renderScanner(session) {
  const capture = session.capture?.snapshot;
  const running = capture?.state === "running";
  const result = capture?.state === "complete" ? capture.result : null;
  const canSave = result?.stability === "stable";
  const busy = Boolean(session.pending);
  renderReferenceCheck(session, result, busy);
  const captureActive = busy || running || Boolean(result);
  byId("scanner-calibration").disabled = captureActive;
  byId("scanner-calibration-confirm").disabled = captureActive;
  const spool = capture?.inventory_spool ?? (session.inline ? null : session.inventory);
  byId("scanner-local-spool").hidden = Boolean(spool) || session.inline;
  byId("scanner-inline").checked = Boolean(session.inline);
  byId("scanner-inline").disabled = captureActive;
  scannerInventorySpool.hidden = !spool;
  if (spool) {
    scannerInventorySpool.textContent = [`Spoolman spool #${spool.spool_id}`, `Filament #${spool.filament_id}`, spool.name, spool.manufacturer, spool.material].filter(Boolean).join(" · ");
    if (capture?.inline_binding) scannerInventorySpool.textContent += ` · ${capture.inline_binding.printer_name} / ${capture.inline_binding.slot_name}`;
  }
  scannerSpool.disabled = Boolean(spool) || captureActive || session.inline;
  scannerRefresh.disabled = captureActive || Boolean(scannerRefresh.dataset.loading);
  byId("scanner-close").disabled = session.pending === "saving";
  byId("scanner-cancel").hidden = !running;
  byId("scanner-cancel").disabled = busy;
  byId("scanner-discard").hidden = !result;
  byId("scanner-discard").disabled = busy;
  scannerStart.hidden = running;
  scannerStart.disabled = busy || scannerDevice.value !== session.deviceId || (!session.inline && !spool && !scannerSpool.value.trim());
  scannerStart.textContent = session.capture ? "Rescan" : "Start capture";
  scannerStart.classList.toggle("secondary", canSave);
  scannerStart.classList.toggle("primary", !canSave);
  scannerSave.hidden = !canSave;
  scannerSave.disabled = busy;
  scannerApplyValues.disabled = busy;
  byId("scanner-apply-label").hidden = !canSave;
  const canUseTDOnly = Number.isFinite(result?.td_mm) && inlineSpoolMatchesEditor(session);
  if (!canUseTDOnly) scannerApplyValues.value = "color-and-td";
  scannerApplyValues.options[1].disabled = !canUseTDOnly;
  scannerSave.textContent = scannerApplyValues.value === "td-only" ? "Save measurement and use TD" : "Save measurement and use color";

  byId("scanner-progress").hidden = !running;
  if (running) {
    byId("scanner-samples").max = capture.target_count;
    byId("scanner-samples").value = capture.sample_count;
    byId("scanner-sample-count").textContent = `${capture.sample_count} / ${capture.target_count}`;
  }
  byId("scanner-review").hidden = !result;
  if (result) {
    byId("scanner-captured-color").replaceChildren(...scannerColor(result.hex));
    byId("scanner-td").textContent = Number.isFinite(result.td_mm) ? `${result.td_mm} mm` : "Unavailable";
    byId("scanner-lab").textContent = result.lab?.map((value) => value.toFixed(2)).join(", ") ?? "Unavailable";
    byId("scanner-source").textContent = capture.simulated ? "Simulated TD1S reading" : "TD1S raw filament";
    const correction = result.raw_data?.device_calibration;
    const original = result.raw_data?.device_reported;
    const calibrationError = result.raw_data?.calibration_error;
    byId("scanner-correction").textContent = calibrationError ? `Correction unavailable: ${calibrationError}` : correction
      ? `${correction.input.name}: device reported ${original.hex}, ${original.td_mm} mm; corrected values shown above. Device repeatability is unchanged.`
      : "None. Values reported by the device; its firmware may already apply hardware calibration.";
    byId("scanner-scope").textContent = capture.scope_id;
    byId("scanner-review-samples").textContent = result.sample_count;
    byId("scanner-review-help").textContent = calibrationError || (canSave
      ? "Saving records the full reading in Chroma's local measurement ledger. Choose which values to load into the editor, then select Use filament there to update the palette."
      : "This reading was unstable. Reposition the filament and rescan.");
    if (canSave && !inlineSpoolMatchesEditor(session)) {
      byId("scanner-review-help").textContent += " To use TD alone, select the same Spoolman spool in the filament editor.";
    }
  }
  const pendingMessages = { starting: "Starting capture…", cancelling: "Cancelling capture…", saving: "Saving measurement…" };
  const status = byId("scanner-capture-status");
  const message = session.error || pendingMessages[session.pending] || capture?.message || "";
  if (status.textContent !== message) status.textContent = message;
  status.classList.toggle("form-error", Boolean(session.error) || ["timeout", "error"].includes(capture?.state));
}

byId("reference-form").addEventListener("submit", (event) => {
  event.preventDefault();
  byId("reference-check").click();
});
for (const id of ["reference-label", "reference-hex", "reference-td"]) {
  byId(id).addEventListener("input", () => {
    const session = scannerSession;
    if (!scannerSessionIsCurrent(session)) return;
    ++session.referenceGeneration;
    session.referenceReport = null;
    session.referencePending = false;
    byId("reference-status").textContent = "";
    renderScanner(session);
  });
}
byId("reference-check").addEventListener("click", async () => {
  const session = scannerSession;
  const capture = session?.capture;
  if (!scannerSessionIsCurrent(session) || capture?.snapshot.state !== "complete" || session.referencePending || !byId("reference-form").reportValidity()) return;
  const generation = ++session.referenceGeneration;
  const current = () => scannerSessionIsCurrent(session) && session.capture === capture && session.referenceGeneration === generation;
  const status = byId("reference-status");
  session.referencePending = true;
  session.referenceReport = null;
  status.textContent = "Checking captured readings…";
  status.classList.remove("form-error");
  renderScanner(session);
  try {
    const report = await request(`/api/scanner/captures/${encodeURIComponent(capture.snapshot.id)}/reference-check`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Chroma-Scanner-Token": capture.token },
      body: JSON.stringify({
        reference_label: byId("reference-label").value.trim() || null,
        reference_hex: byId("reference-hex").value.trim() || null,
        reference_td_mm: byId("reference-td").value === "" ? null : Number(byId("reference-td").value),
      }),
    });
    if (!current()) return;
    session.referenceReport = report;
    status.textContent = report.warnings.join(" ");
  } catch (error) {
    if (!current()) return;
    status.textContent = `Could not check reference. ${error.message}`;
    status.classList.add("form-error");
  } finally {
    if (current()) {
      session.referencePending = false;
      renderScanner(session);
    }
  }
});
byId("reference-download").addEventListener("click", () => {
  const session = scannerSession;
  if (!scannerSessionIsCurrent(session) || !session.referenceReport) return;
  downloadBlob(new Blob([JSON.stringify(session.referenceReport, null, 2)], { type: "application/json" }), "chroma-reference-check.json");
});

byId("scanner-discard").addEventListener("click", () => {
  const session = scannerSession;
  if (!scannerSessionIsCurrent(session) || session.pending || session.capture?.snapshot.state !== "complete") return;
  clearScannerPoll(session);
  session.capture = undefined;
  session.error = "";
  const calibration = byId("scanner-calibration");
  calibration.value = "";
  calibration.dispatchEvent(new Event("change"));
  renderScanner(session);
  calibration.focus();
});

function captureRequest(capture, action = "", keepalive = false) {
  return request(`/api/scanner/captures/${encodeURIComponent(capture.snapshot.id)}${action}`, {
    method: action ? "POST" : "GET",
    headers: { "X-Chroma-Scanner-Token": capture.token },
    cache: "no-store",
    keepalive,
  });
}

function clearScannerPoll(session) {
  clearTimeout(session.pollTimer);
  ++session.pollGeneration;
}

function pollScanner(session, delay = 300) {
  const capture = session.capture;
  if (capture?.snapshot.state !== "running") return;
  const generation = session.pollGeneration;
  const current = () => scannerSessionIsCurrent(session) && session.pollGeneration === generation;
  session.pollTimer = setTimeout(async () => {
    if (!current()) return;
    let nextDelay = 300;
    try {
      const snapshot = await captureRequest(capture);
      if (!current()) return;
      capture.snapshot = snapshot;
      session.error = "";
    } catch (error) {
      if (!current()) return;
      session.error = `Could not check capture status. ${error.message}`;
      if ([403, 404].includes(error.status)) capture.snapshot = { ...capture.snapshot, state: "error" };
      nextDelay = 1000;
    }
    renderScanner(session);
    pollScanner(session, nextDelay);
  }, delay);
}

function cancelDetachedScanner(capture) {
  if (capture?.snapshot.state === "running") {
    captureRequest(capture, "/cancel", true).catch(() => { /* The server expires abandoned captures. */ });
  }
}

function abandonScannerSession() {
  const session = scannerSession;
  if (!session) return;
  scannerSession = undefined;
  clearScannerPoll(session);
  cancelDetachedScanner(session.capture);
}

function closeScanner() {
  abandonScannerSession();
  scannerDialog.close();
}

byId("hardware-settings").addEventListener("click", () => {
  hardwareDialog.showModal();
  hardwareDialog.dispatchEvent(new Event("nix:open"));
  loadMeasurementSelection();
  discoverScanners("hardware");
});
byId("hardware-close").addEventListener("click", () => {
  if (hardwareDialog.dispatchEvent(new Event("cancel", { cancelable: true }))) hardwareDialog.close();
});
for (const prefix of ["hardware", "scanner"]) {
  byId(`${prefix}-refresh`).addEventListener("click", () => discoverScanners(prefix));
}
byId("hardware-device").addEventListener("change", event => { hardwareScannerDeviceId = event.target.value; });

byId("measure-filament").addEventListener("click", () => {
  const device = measurementSelection();
  if (!device) return;
  if (device.source === "nix") {
    const revision = editorRevision;
    const slot = editSlot;
    const details = { material: byId("filament-material").value, manufacturer: byId("filament-brand").value };
    openNixMeasurement({ deviceId: device.device_id,
      context: `${editorLibraryOnly ? "Local filament" : `Slot ${slot}`} · ${byId("filament-name").value || "Unnamed filament"}`,
      label: editorColor.scannerSpoolLabel || byId("filament-name").value || "",
      currentHex: hexInput.value,
      isCurrent: () => editor.open && editorRevision === revision && editSlot === slot,
      saveDetails: editorLibraryOnly ? measurement => saveMeasuredFilamentDetails(measurement, details) : undefined,
      apply: measurement => {
        applyNixColor(measurement, measurement.scope_id.replace(/^local:/, ""));
        applyButton.focus();
      },
    });
    return;
  }
  const filament = {
    ...editorColor,
    name: byId("filament-name").value,
    manufacturer: byId("filament-brand").value,
    material: byId("filament-material").value,
    hex: hexInput.value,
    lab: labInputs.map(({ value }) => value),
  };
  const { inventory } = editorColor;
  scannerSession = { slot: editSlot, revision: editorRevision, deviceId: device.device_id, filament, inventory, libraryOnly: editorLibraryOnly, pollGeneration: 0 };
  scannerApplyValues.value = "color-and-td";
  scannerSpool.value = editorColor.scannerSpoolLabel ?? "";
  byId("scanner-context").textContent = inventory ? `Slot ${editSlot}` : [editorLibraryOnly ? "Local filament" : `Slot ${editSlot}`, filament.name || "Unnamed filament", filament.manufacturer, filament.material].filter(Boolean).join(" · ");
  byId("scanner-current-color").replaceChildren(...scannerColor(hexInput.value));
  renderScanner(scannerSession);
  scannerDialog.showModal();
  discoverScanners("scanner");
});
scannerSpool.addEventListener("input", () => renderScanner(scannerSession));
scannerApplyValues.addEventListener("change", () => renderScanner(scannerSession));
byId("scanner-inline").addEventListener("change", (event) => {
  if (!scannerSession || scannerSession.pending) return;
  scannerSession.inline = event.target.checked;
  scannerSession.capture = undefined;
  renderScanner(scannerSession);
});

scannerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const session = scannerSession;
  if (!scannerSessionIsCurrent(session) || scannerStart.disabled || scannerStart.hidden || scannerDevice.value !== session.deviceId) return;
  session.spoolLabel = scannerSpool.value.trim();
  session.pending = "starting";
  session.capture = undefined;
  session.error = "";
  renderScanner(session);
  try {
    const identity = session.inline ? { inline: true } : session.inventory ? {
      inventory_spool_id: session.inventory.spool_id,
      inventory_scope_id: session.inventory.spool_scope_id,
    } : { scope_id: `local:${session.spoolLabel}` };
    const calibrationId = byId("scanner-calibration").value;
    if (calibrationId && !byId("scanner-calibration-confirm").checked) throw new Error("Confirm the device setup before using this calibration.");
    const snapshot = await postJSON("/api/scanner/captures", {
      device_id: session.deviceId, ...identity,
      ...(calibrationId ? { calibration_id: calibrationId, calibration_confirmed: true } : {}),
    });
    const capture = { token: snapshot.token, snapshot };
    if (!scannerSessionIsCurrent(session)) {
      cancelDetachedScanner(capture);
      return;
    }
    session.capture = capture;
    pollScanner(session);
  } catch (error) {
    session.error = error.message;
  } finally {
    session.pending = "";
    if (scannerSessionIsCurrent(session)) renderScanner(session);
  }
});

byId("scanner-cancel").addEventListener("click", async () => {
  const session = scannerSession;
  if (!scannerSessionIsCurrent(session) || session.pending || session.capture?.snapshot.state !== "running") return;
  const capture = session.capture;
  session.pending = "cancelling";
  session.error = "";
  clearScannerPoll(session);
  renderScanner(session);
  try {
    capture.snapshot = await captureRequest(capture, "/cancel");
  } catch (error) {
    session.error = error.message;
  } finally {
    session.pending = "";
    if (scannerSessionIsCurrent(session)) {
      renderScanner(session);
      pollScanner(session);
    }
  }
});

scannerSave.addEventListener("click", async () => {
  const session = scannerSession;
  if (!scannerSessionIsCurrent(session) || scannerSave.disabled || scannerSave.hidden) return;
  const capture = session.capture;
  const tdOnly = scannerApplyValues.value === "td-only";
  if (tdOnly && (!Number.isFinite(capture.snapshot.result?.td_mm) || !inlineSpoolMatchesEditor(session))) {
    renderScanner(session);
    return;
  }
  session.pending = "saving";
  session.error = "";
  renderScanner(session);
  try {
    capture.saved ??= await captureRequest(capture, "/save");
    const { measurement, palette_values: values } = capture.saved;
    if (session.libraryOnly) await saveMeasuredFilamentDetails(measurement, session.filament);
    if (!scannerSessionIsCurrent(session)) return;
    const source = capture.snapshot.simulated ? "Simulated TD1S measurement" : "TD1S measurement";
    let inventory = session.inline ? capture.snapshot.inventory_spool : session.inventory;
    if (inventory) {
      inventory = { ...inventory, ...capture.snapshot.inventory_spool };
      if (!capture.snapshot.simulated) {
        inventory = { ...inventory, palette_values: values, color_source: "Local spool measurement", local_measurement_id: measurement.id };
      }
    }
    const { name, manufacturer, material } = session.inline && inventory && !tdOnly ? inventory : session.filament;
    const color = tdOnly ? session.filament : { ...values, source, synthetic: false };
    const scannerInput = !tdOnly && !capture.snapshot.simulated && measurement.source === "biqu-td1s"
      && !measurement.raw_data?.simulated && !Object.hasOwn(measurement.raw_data || {}, "device_calibration")
      ? scannerInputFor(values) : undefined;
    fillEditor({ ...color, name, manufacturer, material, td_mm: values.td_mm, tdSource: source, simulated: Boolean(capture.snapshot.simulated) || Boolean(tdOnly && session.filament.simulated), scannerSpoolLabel: inventory ? undefined : session.spoolLabel, inventory, scannerInput });
    byId("save-catalogue").checked = false;
    updateEditorColorSource(`Measurement saved in Chroma's local ledger. ${editorLibraryOnly ? "You can close this window." : "Use filament to update the palette."}${inventory && !capture.snapshot.simulated ? " Open Integrations to review and save it to Spoolman." : ""} `);
    closeScanner();
    applyButton.focus();
  } catch (error) {
    session.error = error.message;
  } finally {
    session.pending = "";
    if (scannerSessionIsCurrent(session)) renderScanner(session);
  }
});

byId("scanner-close").addEventListener("click", closeScanner);
scannerDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  if (scannerSession?.pending !== "saving") closeScanner();
});
scannerDialog.addEventListener("close", () => { if (!scannerDialog.open) abandonScannerSession(); });
window.addEventListener("pagehide", () => { if (scannerDialog.open) closeScanner(); });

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
  if (!solution || loadingModel) return;
  const payload = {
    model: modelName,
    mix_model: solution.mix_model,
    prediction: solution.prediction,
    step_percent: automaticStepPercent,
    filaments: palette,
    filament_usage: solution.filament_usage,
    ...printCalibrationSettings(activePrintCalibration),
    ...(solution.response_profile ? { response_profile: solution.response_profile, print_context: solution.print_context } : {}),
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
  const slicer = byId("conversion-slicer").value;
  const target = conversionTargets[slicer];
  const differentSlicer = (activePrintCalibration && activePrintCalibration.context.slicer !== slicer)
    || (activeResponseProfile && activeResponseProfile.context.slicer !== slicer);
  const disabled = !target?.available || Boolean(activeExport) || loadingModel || !solution?.recipes.length || differentSlicer;
  const convertButton = byId("convert");
  convertButton.disabled = disabled;
  convertButton.querySelector("span").textContent = activeExport === "model" ? "Converting…" : "Download converted 3MF";
  const samples = byId("download-color-samples");
  samples.disabled = disabled;
  samples.querySelector("span").textContent = activeExport === "color-samples" ? "Creating color samples…" : "Download color samples";
  for (const button of byId("recipes").querySelectorAll(".recipe-sample, .recipe-coupon")) button.disabled = disabled;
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
  const slicer = byId("conversion-slicer").value;
  const target = conversionTargets[slicer];
  byId("conversion-target").textContent = target?.profile ?? "";
  byId("conversion-note").textContent = !target?.available
    ? `${target?.name ?? "3MF"} export is unavailable on this server. ${target?.setup_help ?? "You can still preview models and download recipe plans."}`
    : target.portable
      ? "Open in OrcaSlicer 2.5.3 with your own printer and actual nozzle selected. Apply the published color settings, review layer height and filament mapping, then arrange and slice. No printer preset is included."
      : `Export replaces the original printer, process and filament presets with those shown above. Review the project and physical slot mapping in ${target.name} before printing.`;
  byId("conversion-warning").hidden = !target?.available;
  byId("conversion-warning-bambu").hidden = slicer !== "bambu";
  updateExportControls();
}

byId("conversion-slicer").addEventListener("change", () => {
  const slicer = byId("conversion-slicer").value;
  let refreshRecipes = printCalibrationBusy === "activating" || responseProfileBusy === "activating";
  closePaletteAdvisor();
  if (activeResponseProfile && activeResponseProfile.context.slicer !== slicer) {
    clearResponseProfile();
    setStatus("Printed response cleared because the slicer changed.");
    refreshRecipes = true;
  }
  if (activePrintCalibration && activePrintCalibration.context.slicer !== slicer) {
    activePrintCalibration = undefined;
    printCalibrationConfirm.checked = false;
    if (loadingModel) refreshPrintCalibration();
    setStatus("Print calibration cleared because the slicer changed.");
    refreshRecipes = true;
  }
  try { localStorage.setItem("chroma.export-slicer", slicer); } catch { /* Storage is optional. */ }
  updateConversionTarget();
  // A new solve also invalidates an activation that has not become active yet.
  if (refreshRecipes && !loadingModel) solve();
});

byId("convert").addEventListener("click", async () => {
  const slicer = byId("conversion-slicer").value;
  const target = conversionTargets[slicer];
  if (!target?.available || !solution || activeExport || loadingModel) return;
  const settings = { ...solveSettings(), slicer, plate: scene.selected_plate ?? null };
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

byId("download-color-samples").addEventListener("click", () => downloadColorSamples());
async function downloadColorSamples(onlyHex, coupon = false) {
  const slicer = byId("conversion-slicer").value;
  if (!conversionTargets[slicer]?.available || !solution || activeExport || loadingModel) return;
  const targets = scene.targets.map(({ hex }) => hex).filter(hex => !onlyHex || hex === onlyHex);
  if (!targets.length) return;
  const overrides = new Map();
  scene.targets.forEach(({ hex }, index) => {
    if (onlyHex && hex !== onlyHex) return;
    const { indices, ratios } = solution.recipes[index];
    overrides.set(hex, { indices, ratios });
  });
  const settings = solveSettings(targets, overrides);
  const requestId = modelRequest;
  activeExport = coupon ? "coupon" : "color-samples";
  updateExportControls();
  setStatus(coupon ? "Creating fixture coupon…" : "Creating color samples…");
  try {
    const response = await fetch(coupon ? "/api/coupon" : "/api/color-samples", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...settings, slicer }),
    });
    if (!response.ok) throw new Error(await responseError(response));
    downloadBlob(await response.blob(), downloadFilename(response, coupon ? "chroma-coupon.3mf" : "chroma-color-samples.3mf"));
    if (requestId === modelRequest) setStatus("");
  } catch (error) {
    if (requestId === modelRequest) setStatus(error.message, true);
  } finally {
    activeExport = undefined;
    updateExportControls();
  }
}

byId("download-swatches").addEventListener("click", async () => {
  const slicer = byId("conversion-slicer").value;
  if (!conversionTargets[slicer]?.available || !solution || activeExport || loadingModel || !selectedSwatches.size) return;
  const targets = scene.targets.map(({ hex }) => hex).filter((hex) => selectedSwatches.has(hex));
  const overrides = new Map(recipeOverrides);
  if (preferFewerFilaments.checked) {
    // A smaller set of targets can have a different optimal slot set.
    scene.targets.forEach(({ hex }, index) => {
      if (!selectedSwatches.has(hex)) return;
      const { indices, ratios } = solution.recipes[index];
      overrides.set(hex, { indices, ratios });
    });
  }
  const settings = solveSettings(targets, overrides);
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

request("/api/config").then(({ persistent_catalogue: canSave, saved_measurements_available: canLoadSaved, max_upload_bytes: maxUpload, max_filaments: maxSlots, conversion_targets: targets, default_conversion_target: defaultTarget, catalogues: sources, default_catalogue: defaultSource, scanner_available: canScan, nix_available: canDetectNix, inventory_available: canImportInventory }) => {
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
  updatePaletteAdvisorAvailability();
  updateCatalogueCredit();
  if (editor.open) searchCatalogue();
  if (settingsDialog.open || editor.open) refreshCatalogueStatus();
  byId("save-catalogue-option").hidden = !canSave;
  byId("choose-saved-measurement").hidden = !canLoadSaved;
  byId("local-filaments-open").hidden = !canLoadSaved;
  byId("hardware-settings").hidden = !canScan && !canDetectNix;
  byId("sample-measurement-open").hidden = !canDetectNix;
  configureMeasurementDevices({ td1s: canScan, nix: canDetectNix });
  byId("inventory-settings").hidden = !canImportInventory;
  byId("choose-inventory").hidden = !canImportInventory;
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
  const preferred = activeResponseProfile?.context.slicer ?? activePrintCalibration?.context.slicer
    ?? [savedTarget, defaultTarget, ...Object.keys(conversionTargets)].find((slicer) => Object.hasOwn(conversionTargets, slicer) && conversionTargets[slicer].available);
  if (preferred) selector.value = preferred;
  selector.disabled = !selector.options.length;
  updateConversionTarget();
}).catch(() => {
  catalogueSource.textContent = "Could not load filament databases. You can still enter filament details manually.";
  updateConversionTarget();
});
