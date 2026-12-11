const byId = (id) => document.getElementById(`nix-${id}`);
const dialog = document.getElementById("hardware-dialog");
let generation = 0;
let discovery;
let current;
let history = [];
let available = false;
let busy = false;
let saving = false;

async function request(path, options) {
  const response = await fetch(`/api/nix/${path}`, { cache: "no-store", ...options });
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "The Nix request failed.");
  return payload;
}
function controls() {
  document.getElementById("hardware-close").disabled = saving;
  byId("capture").disabled = busy || !available || !byId("devices").value || !byId("label").value.trim();
  byId("detect").disabled = busy || Boolean(discovery);
  byId("devices").disabled = busy || !byId("devices").options.length;
  byId("label").disabled = busy;
  byId("save").disabled = busy || !current?.capture_token || current.saved;
  byId("discard").disabled = busy || !current;
  byId("history").disabled = busy;
}
function discardCapture(capture) {
  if (!capture?.capture_token) return;
  return request(`captures/${capture.capture_id}/discard`, {
    method: "POST", headers: { "X-Chroma-Nix-Token": capture.capture_token },
  }).catch(() => {});
}
function render() {
  byId("result").hidden = !current;
  if (current) {
    const measurement = current.measurement;
    const ref = byId("reference").value;
    const color = measurement.raw_data?.colors?.[ref] || (ref === "D65" ? measurement : undefined);
    const valid = color && /^#[a-f0-9]{6}$/i.test(color.hex) && Array.isArray(color.lab) && color.lab.length === 3 && color.lab.every(Number.isFinite);
    byId("result-label").textContent = measurement.raw_data?.sample_label || measurement.scope_id;
    byId("hex").textContent = valid ? color.hex : "";
    byId("swatch").style.backgroundColor = valid ? color.hex : "";
    byId("lab").textContent = valid ? `CIELAB (${ref} / 2°): ${color.lab.map((v) => v.toFixed(2)).join(", ")}` : `${ref} result is unavailable in this saved reading.`;
    byId("details").textContent = `M2 · ${measurement.raw_data?.firmware || "Firmware unrecorded"} · ${new Date(measurement.measured_at).toLocaleString()} · ${current.saved ? "Saved locally" : "Not saved"}`;
    byId("discard").textContent = current.saved ? "Close reading" : "Discard reading";
  }
  controls();
}
async function loadHistory() {
  const version = generation;
  try {
    const result = await request("measurements");
    if (version !== generation || !dialog.open) return;
    history = result.measurements;
    byId("history").replaceChildren(new Option("Choose a saved reading", ""), ...history.map((m, i) => new Option(`${m.raw_data?.sample_label || m.scope_id} · ${new Date(m.measured_at).toLocaleString()}`, String(i))));
    byId("history-status").textContent = history.length ? `${history.length} recent readings. Select one to view or download.` : "No saved Nix readings yet.";
  } catch (error) {
    if (version === generation && dialog.open) byId("history-status").textContent = error.message;
  }
}
function reset() {
  generation += 1;
  discovery?.abort();
  discovery = undefined;
  discardCapture(current);
  current = undefined;
  available = false;
  busy = false;
  byId("devices").replaceChildren(new Option("Detect a device first", ""));
  for (const id of ["status", "setup", "capture-status"]) byId(id).textContent = "";
  render();
}
dialog.addEventListener("nix:open", () => { reset(); loadHistory(); });
dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
dialog.addEventListener("close", () => { if (!dialog.open) reset(); });
byId("label").addEventListener("input", controls);
byId("devices").addEventListener("change", controls);
byId("reference").addEventListener("change", render);
byId("history-refresh").addEventListener("click", loadHistory);
byId("history").addEventListener("change", () => {
  if (!byId("history").value || busy) return;
  discardCapture(current);
  current = { measurement: history[Number(byId("history").value)], saved: true };
  byId("capture-status").textContent = "Showing a saved printed measurement.";
  render();
});
byId("detect").addEventListener("click", async () => {
  if (!dialog.open || busy || discovery) return;
  const version = generation;
  const controller = new AbortController();
  discovery = controller;
  available = false;
  controls();
  byId("status").textContent = "Detecting Nix USB devices…";
  try {
    const result = await request("devices", { signal: controller.signal });
    if (version !== generation || !dialog.open) return;
    available = result.capture.available;
    byId("devices").replaceChildren(...result.devices.map((d, i) => new Option(`Nix USB device ${i + 1}`, d.id)));
    byId("setup").textContent = result.capture.reason || "";
    byId("status").textContent = result.devices.length ? `Found ${result.devices.length} possible Nix USB device${result.devices.length === 1 ? "." : "s."}` : "No Nix USB candidates found.";
  } catch (error) {
    if (version === generation && dialog.open) byId("status").textContent = error.message;
  } finally {
    if (version === generation) { discovery = undefined; controls(); }
  }
});
byId("capture").addEventListener("click", async () => {
  if (byId("capture").disabled) return;
  const version = generation;
  const previous = current;
  current = undefined;
  busy = true;
  render();
  byId("capture-status").textContent = "Scanning. Keep the Nix flat against the sample…";
  try {
    await discardCapture(previous);
    if (version !== generation || !dialog.open) return;
    const result = await request("captures", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device_id: byId("devices").value, label: byId("label").value.trim() }) });
    if (version !== generation || !dialog.open) { discardCapture(result); return; }
    current = result;
    byId("capture-status").textContent = "Scan complete. Review the reading, then save it if you want to keep it.";
  } catch (error) {
    if (version === generation && dialog.open) byId("capture-status").textContent = error.message;
  } finally {
    if (version === generation) { busy = false; render(); }
  }
});
byId("save").addEventListener("click", async () => {
  if (byId("save").disabled) return;
  const version = generation;
  const capture = current;
  busy = true;
  saving = true;
  controls();
  try {
    const saved = await request(`captures/${capture.capture_id}/save`, { method: "POST", headers: { "X-Chroma-Nix-Token": capture.capture_token } });
    if (version !== generation || current !== capture) return;
    current = { ...capture, ...saved };
    byId("capture-status").textContent = "Saved to the local printed-measurement ledger.";
    loadHistory();
  } catch (error) {
    if (version === generation) byId("capture-status").textContent = error.message;
  } finally {
    saving = false;
    if (version === generation) { busy = false; render(); }
  }
});
byId("discard").addEventListener("click", () => {
  if (busy) return;
  discardCapture(current);
  current = undefined;
  byId("capture-status").textContent = "";
  render();
});
byId("download").addEventListener("click", () => {
  if (!current) return;
  const blob = new Blob([JSON.stringify({ schema_version: 1, measurements: [current.measurement] }, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "chroma-nix-printed-measurement.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
