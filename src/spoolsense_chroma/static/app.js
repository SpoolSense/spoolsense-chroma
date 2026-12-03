"use strict";

const byId = (id) => document.getElementById(id);
const examplePalette = [
  { slot: 1, name: "Cyan", hex: "#009BAF" },
  { slot: 2, name: "Yellow", hex: "#F4CC36" },
  { slot: 3, name: "Magenta", hex: "#DF4684" },
  { slot: 4, optional: "black", name: "Black", hex: "#242628" },
  { slot: 5, name: "White", hex: "#F4F3E9" },
].map((filament) => ({ ...filament, material: "PLA", manufacturer: "", synthetic: true }));

let palette = [...examplePalette];
let scene;
let modelName = "";
let modelFile;
let converting = false;
let conversionAvailable = true;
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
let catalogueSelection = false;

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

function renderPalette() {
  const list = byId("palette-slots");
  list.replaceChildren();
  for (const filament of palette) {
    const button = element("button", "slot");
    button.type = "button";
    button.setAttribute("aria-label", `Edit slot ${filament.slot}, ${filament.name}`);
    const text = element("span");
    const details = [filament.manufacturer, filament.material, filament.synthetic ? "Example" : filament.lab ? "Measured CIELAB" : "Hex estimate"];
    text.append(element("span", "slot-name", filament.name), element("span", "slot-detail", details.filter(Boolean).join(" · ")));
    button.append(element("span", "slot-number", String(filament.slot).padStart(2, "0")), swatch(filament.hex), text, element("span", "chevron", "›"));
    button.addEventListener("click", () => openEditor(filament.slot));
    list.append(button);
  }
  const materialCount = new Set(palette.map(({ material }) => material.trim().toLowerCase())).size;
  showMessage("material-warning", materialCount > 1 ? "Mixed material types. Use matching materials for a print." : "");
  byId("capacity").textContent = `${palette.length} / 7`;
  byId("palette-summary").textContent = palette.some(({ synthetic }) => synthetic) ? "Includes synthetic examples. Edit a slot to choose a catalogue color." : "Loaded filament colors";
  byId("add-slot").disabled = palette.filter(({ optional }) => optional === "extra").length >= 2;
  byId("restore-black").hidden = palette.some(({ optional }) => optional === "black");
}

function renderWarnings() {
  const warnings = [...new Set([...(scene?.warnings ?? []), ...(solution?.warnings ?? [])])];
  const node = byId("warning-list");
  node.replaceChildren(...warnings.map((warning) => element("p", "", warning)));
  node.hidden = warnings.length === 0;
}

function hexCell(hex) {
  const content = element("span", "swatch-cell");
  content.append(swatch(hex), element("span", "hex", hex));
  const cell = element("td");
  cell.append(content);
  return cell;
}

function renderRecipes() {
  const rows = byId("recipes");
  rows.replaceChildren();
  byId("download").disabled = !solution?.recipes.length || loadingModel;
  updateConvertButton();
  renderWarnings();

  if (!solution) return;
  let largerDifferences = 0;
  solution.recipes.forEach((recipe, index) => {
    const row = element("tr");
    const targetCell = hexCell(scene.targets[index].hex);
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
    if (recipe.out_of_gamut) {
      largerDifferences += 1;
      metric.title = "Outside the palette’s color range";
      metric.setAttribute("aria-label", `${metric.textContent}, outside the palette’s color range`);
    }
    metricCell.append(metric);
    row.append(targetCell, predictedCell, mixCell, metricCell);
    rows.append(row);
  });
  const count = solution.recipes.length;
  const caution = largerDifferences ? ` · ${largerDifferences} outside palette range` : "";
  byId("results-summary").textContent = `${count} ${count === 1 ? "target" : "targets"} · 10% mixing steps${caution}`;
}

function solveSettings() {
  return {
    targets: scene.targets.map(({ hex }) => hex),
    filaments: palette.map(({ name, manufacturer, hex, material, lab }) => ({
      name, manufacturer: manufacturer || "Unspecified", hex, material, lab,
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
  setStatus(file ? "Reading 3MF…" : "Loading the built-in model…");
  try {
    const result = file
      ? await request("/api/preview", { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file })
      : await request("/api/demo");
    if (currentRequest !== modelRequest) return;
    const geometry = buildGeometry(result.meshes);
    scene = result;
    modelFile = file;
    modelName = file ? file.name : (result.name ?? "Orbital Scout");
    byId("model-label").textContent = file ? modelName : `${modelName} · Built-in 3MF`;
    const triangleCount = scene.meshes.reduce((total, mesh) => total + mesh.triangles.length, 0);
    byId("model-metrics").textContent = `${triangleCount.toLocaleString()} triangles`;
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
  byId("filament-name").value = filament.name ?? "";
  byId("filament-brand").value = filament.manufacturer ?? "";
  byId("filament-material").value = filament.material ?? "PLA";
  byId("filament-hex").value = filament.hex ?? "";
  labInputs.forEach((input, index) => { input.value = filament.lab?.[index] ?? ""; });
  byId("form-error").textContent = "";
}

function openEditor(slot) {
  editSlot = slot;
  form.reset();
  const filament = palette.find((entry) => entry.slot === slot);
  const suggestion = !palette.some(({ optional }) => optional === "extra") ? { name: "Warm red", hex: "#C83229" } : { name: "Deep blue", hex: "#264A9B" };
  fillEditor(filament ?? suggestion);
  byId("edit-heading").textContent = `${filament ? "Edit" : "Add"} filament · Slot ${slot}`;
  byId("remove-slot").hidden = !filament?.optional;
  byId("remove-slot").disabled = false;
  applyButton.disabled = false;
  byId("close-dialog").disabled = false;
  for (const input of [searchInput, brandInput, typeInput]) input.value = "";
  catalogueSelection = false;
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
        entry.lab ? "Measured CIELAB" : entry.origin === "manual" ? "Custom hex" : "Catalogue hex",
        entry.origin === "manual" ? "Local entry" : "",
      ];
      label.append(element("span", "slot-name", entry.name), element("span", "slot-detail", details.filter(Boolean).join(" · ")));
      button.append(swatch(entry.hex), label);
      button.addEventListener("click", () => {
        catalogueSelection = true;
        fillEditor(entry);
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

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = labInputs.map(({ value }) => value);
  const hasLab = values.some(Boolean);
  const errorNode = byId("form-error");
  const filament = {
    name: byId("filament-name").value.trim(),
    manufacturer: byId("filament-brand").value.trim(),
    material: byId("filament-material").value.trim(),
    hex: byId("filament-hex").value.toUpperCase(),
    lab: hasLab ? values.map(Number) : null,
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
  const synthetic = previous?.synthetic && !catalogueSelection && filament.hex === previous.hex && !filament.lab;
  const updated = { ...filament, slot, synthetic, optional: previous ? previous.optional : "extra" };
  updatePalette(previous ? palette.map((entry) => entry.slot === slot ? updated : entry) : [...palette, updated]);
  editor.close();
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
    mix_model: "naive-lab",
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

function updateConvertButton() {
  const button = byId("convert");
  button.disabled = !conversionAvailable || converting || loadingModel || !solution?.recipes.length;
  button.querySelector("span").textContent = converting ? "Converting…" : "Download converted 3MF";
}

byId("convert").addEventListener("click", async () => {
  if (!solution || converting || loadingModel) return;
  const settings = solveSettings();
  const file = modelFile;
  const requestId = modelRequest;
  converting = true;
  updateConvertButton();
  setStatus("Creating Bambu Studio project…");
  try {
    let source = file;
    if (!source) {
      const response = await fetch("/api/demo.3mf");
      if (!response.ok) throw new Error(await responseError(response));
      source = await response.blob();
    }
    const body = new FormData();
    body.append("file", source, file?.name ?? "chroma-demo.3mf");
    body.append("settings", JSON.stringify(settings));
    const response = await fetch("/api/convert", { method: "POST", body });
    if (!response.ok) throw new Error(await responseError(response));
    const disposition = response.headers.get("Content-Disposition") ?? "";
    const filename = disposition.match(/filename="([^"]+)"/i)?.[1] ?? "chroma-converted.3mf";
    downloadBlob(await response.blob(), filename);
    if (requestId === modelRequest) setStatus("");
  } catch (error) {
    if (requestId === modelRequest) setStatus(error.message, true);
  } finally {
    converting = false;
    updateConvertButton();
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
  yaw = 0.55;
  pitch = 0.29;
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

request("/api/config").then(({ persistent_catalogue: canSave, max_upload_bytes: maxUpload, conversion_available: canConvert, catalogues: sources, default_catalogue: defaultSource }) => {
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
  conversionAvailable = canConvert !== false;
  if (!conversionAvailable) byId("conversion-note").textContent = "Conversion is unavailable on this server. You can still preview models and download recipe plans.";
  updateConvertButton();
}).catch(() => {
  catalogueSource.textContent = "Could not load filament databases. You can still enter filament details manually.";
});
