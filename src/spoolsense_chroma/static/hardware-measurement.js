window.ChromaMeasurements = (() => {
const byId = id => document.getElementById(id);
let selection = { enabled: false, source: "td1s", device_id: "" };
let supported = {};
let ready = false;
let settingsLoad;
let savePending = false;
let draftDevices = {};
let restoringDevice = false;

async function request(path, options) {
  const response = await fetch(path, { cache: "no-store", ...options });
  const body = await response.json();
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "The measurement request failed.");
  return body;
}

function measurementSelection() {
  return ready && selection.enabled && supported[selection.source] ? { ...selection } : undefined;
}

function renderSelection() {
  const source = byId("hardware-measurement-source").value;
  byId("hardware-td1s").hidden = source !== "td1s" || !supported.td1s;
  byId("nix-hardware").hidden = source !== "nix" || !supported.nix;
  const busy = Boolean(settingsLoad) || savePending;
  byId("hardware-measurement-source").disabled = busy;
  byId("hardware-measurement-save").disabled = busy;
  byId("hardware-measurement-disable").disabled = busy;
  byId("hardware-measurement-disable").hidden = !ready || !selection.enabled;
  const active = measurementSelection();
  byId("measure-filament").hidden = !active;
  byId("measurement-device-hint").hidden = Boolean(active) || !Object.values(supported).some(Boolean);
  byId("measure-filament").title = active?.source === "nix" ? "Measure a printed sample with Nix Mini 3" : "Measure loose filament with TD1S";
}

function restoreDevice(source = byId("hardware-measurement-source").value) {
  if (source !== byId("hardware-measurement-source").value) return;
  const devices = byId(source === "nix" ? "nix-devices" : "hardware-device");
  const deviceId = draftDevices[source] ?? (selection.source === source ? selection.device_id : "");
  if (deviceId && [...devices.options].some(option => option.value === deviceId)) {
    devices.value = deviceId;
    restoringDevice = true;
    devices.dispatchEvent(new Event("change"));
    restoringDevice = false;
  }
}

async function loadMeasurementSelection() {
  if (!Object.values(supported).some(Boolean)) return;
  draftDevices = {};
  if (savePending) return;
  settingsLoad?.abort();
  const load = new AbortController();
  settingsLoad = load;
  renderSelection();
  try {
    const saved = await request("/api/hardware/settings", { signal: load.signal });
    if (settingsLoad !== load) return;
    selection = saved;
    ready = true;
    byId("hardware-measurement-source").value = selection.source;
    byId("hardware-measurement-status").textContent = selection.enabled
      ? `${selection.source === "nix" ? "Nix Mini 3" : "TD1S"} enabled for filament measurements.`
      : "Filament measurements are disabled. Select a device and save to enable it.";
    restoreDevice();
    document.dispatchEvent(new Event("measurement-selection-changed"));
  } catch (error) {
    if (settingsLoad !== load) return;
    ready = false;
    byId("hardware-measurement-status").textContent = error.message;
  } finally {
    if (settingsLoad === load) {
      settingsLoad = undefined;
      renderSelection();
    }
  }
}

function configureMeasurementDevices({ td1s, nix }) {
  supported = { td1s, nix };
  for (const option of byId("hardware-measurement-source").options) option.disabled = !supported[option.value];
  loadMeasurementSelection();
}

byId("hardware-measurement-source").addEventListener("change", () => {
  renderSelection();
  restoreDevice();
  byId("hardware-measurement-status").textContent = "Select a connected device, then save to enable it for measurements.";
});
document.addEventListener("scanner-devices-updated", () => restoreDevice("td1s"));
document.addEventListener("nix-devices-updated", () => restoreDevice("nix"));
for (const [source, id] of [["td1s", "hardware-device"], ["nix", "nix-devices"]]) {
  byId(id).addEventListener("change", () => {
    if (!restoringDevice) draftDevices[source] = byId(id).value;
  });
}
async function saveMeasurementSelection(enabled) {
  if (settingsLoad || savePending) return;
  const source = enabled ? byId("hardware-measurement-source").value : selection.source;
  const devices = byId(source === "nix" ? "nix-devices" : "hardware-device");
  const deviceId = enabled ? devices.value : selection.device_id;
  if (enabled && !deviceId) {
    byId("hardware-measurement-status").textContent = "Detect and select a connected device first.";
    return;
  }
  savePending = true;
  renderSelection();
  try {
    selection = await request("/api/hardware/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source, enabled, device_id: deviceId }),
    });
    ready = true;
    byId("hardware-measurement-status").textContent = enabled
      ? `${source === "nix" ? "Nix Mini 3" : "TD1S"} enabled. Measure filament now uses this device.`
      : "Filament measurements disabled.";
    document.dispatchEvent(new Event("measurement-selection-changed"));
  } catch (error) {
    byId("hardware-measurement-status").textContent = error.message;
  } finally {
    savePending = false;
    renderSelection();
  }
}
byId("hardware-measurement-save").addEventListener("click", () => saveMeasurementSelection(true));
byId("hardware-measurement-disable").addEventListener("click", () => saveMeasurementSelection(false));

const dialog = byId("nix-filament-dialog");
const field = id => byId(`nix-filament-${id}`);
let session;
function current(value) { return session === value && dialog.open && value.isCurrent(); }
function discard(capture) {
  if (!capture?.capture_token) return;
  return request(`/api/nix/captures/${capture.capture_id}/discard`, {
    method: "POST", headers: { "X-Chroma-Nix-Token": capture.capture_token },
  }).catch(() => {});
}
function renderMeasurement() {
  const busy = Boolean(session?.busy);
  field("close").disabled = session?.busy === "saving";
  field("capture").disabled = busy || !session?.connected || !field("label").value.trim();
  field("label").disabled = busy || Boolean(session?.capture);
  field("result").hidden = !session?.capture;
  field("save").disabled = busy || !session?.capture;
  if (session?.capture) {
    const m = session.capture.measurement;
    field("hex").textContent = m.hex;
    field("swatch").style.backgroundColor = m.hex;
    field("lab").textContent = `Measured CIELAB (D65 / 2°): ${m.lab.map(value => value.toFixed(2)).join(", ")}`;
    field("capture").textContent = "Rescan printed sample";
  }
}

async function openNixMeasurement(options) {
  discard(session?.capture);
  if (dialog.open) dialog.close();
  const value = { ...options, connected: false, busy: "detecting" };
  session = value;
  field("context").textContent = options.context;
  field("label").value = options.label.slice(0, 120);
  field("current").textContent = options.currentHex || "No current color";
  field("capture").textContent = "Scan printed sample";
  field("status").textContent = "Checking the selected Nix…";
  dialog.showModal();
  renderMeasurement();
  try {
    const result = await request("/api/nix/devices");
    if (!current(value)) return;
    value.connected = result.capture.available && result.devices.some(device => device.id === options.deviceId);
    field("status").textContent = value.connected ? "Selected Nix connected. Position the printed sample, then scan."
      : "Selected Nix is unavailable. Reconnect it or select a device in Hardware.";
  } catch (error) {
    if (current(value)) field("status").textContent = error.message;
  } finally {
    if (current(value)) { value.busy = ""; renderMeasurement(); }
  }
}

field("label").addEventListener("input", renderMeasurement);
field("capture").addEventListener("click", async () => {
  const value = session;
  if (!value || !current(value) || field("capture").disabled) return;
  value.busy = "capturing";
  const previous = value.capture;
  value.capture = undefined;
  renderMeasurement();
  field("status").textContent = "Scanning. Keep the Nix flat against the printed sample…";
  try {
    await discard(previous);
    if (!current(value)) return;
    const label = field("label").value.trim();
    const capture = await request("/api/nix/captures", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_id: value.deviceId, label, spool_label: label }),
    });
    if (!current(value)) { discard(capture); return; }
    value.capture = capture;
    field("status").textContent = "Capture complete. Review the color before saving.";
  } catch (error) {
    if (current(value)) field("status").textContent = error.message;
  } finally {
    if (current(value)) { value.busy = ""; renderMeasurement(); }
  }
});
field("save").addEventListener("click", async () => {
  const value = session;
  if (!value || !current(value) || field("save").disabled) return;
  value.busy = "saving";
  renderMeasurement();
  try {
    const capture = value.capture;
    capture.savedResult ??= await request(`/api/nix/captures/${capture.capture_id}/save`, {
      method: "POST", headers: { "X-Chroma-Nix-Token": capture.capture_token },
    });
    await value.saveDetails?.(capture.savedResult.measurement);
    if (!current(value)) return;
    value.apply(capture.savedResult.measurement);
    dialog.close();
  } catch (error) {
    if (current(value)) field("status").textContent = error.message;
  } finally {
    if (current(value)) { value.busy = ""; renderMeasurement(); }
  }
});
field("close").addEventListener("click", () => { if (session?.busy !== "saving") dialog.close(); });
dialog.addEventListener("cancel", event => { if (session?.busy === "saving") event.preventDefault(); });
dialog.addEventListener("close", () => {
  if (dialog.open) return;
  const previous = session;
  session = undefined;
  discard(previous?.capture);
});

return { configureMeasurementDevices, loadMeasurementSelection, measurementSelection, openNixMeasurement };
})();
