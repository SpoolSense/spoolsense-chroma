"use strict";

(() => {
  const settingsDialog = byId("integrations-dialog");
  const form = byId("rfid-settings-form");
  const settingsStatus = byId("rfid-settings-status");
  const trustSpoolmanIds = byId("rfid-trust-spoolman");
  const fields = { device_id: "device", scanner_host: "host", broker_host: "broker", broker_port: "port", broker_username: "username" };
  const reader = byId("rfid-dialog");
  let settingsGeneration = 0;
  let settingsSaving = false;
  let spoolmanNamespace = null;
  let draftReaderEndpoint;
  let session;

  function lockSettings(locked) {
    for (const input of form.querySelectorAll("input, button")) input.disabled = locked;
  }
  function activeReaderEndpoint() {
    const value = (id) => byId(`rfid-${id}`).value.trim().toLowerCase();
    const broker = value("broker");
    return JSON.stringify(broker
      ? [value("device"), "mqtt", broker, Number(value("port"))]
      : [value("device"), "http", value("host")]);
  }
  function populate(settings) {
    spoolmanNamespace = settings.spoolman_namespace || null;
    for (const [key, id] of Object.entries(fields)) byId(`rfid-${id}`).value = settings[key] ?? (key === "broker_port" ? 1883 : "");
    byId("rfid-password").value = "";
    byId("rfid-password").placeholder = settings.auth_configured || settings.password_configured ? "Password configured; leave blank to retain" : "";
    byId("rfid-clear-password").checked = false;
    trustSpoolmanIds.checked = Boolean(settings.trust_spoolman_ids);
    draftReaderEndpoint = activeReaderEndpoint();
  }
  form.addEventListener("input", () => {
    const endpoint = activeReaderEndpoint();
    if (endpoint !== draftReaderEndpoint) trustSpoolmanIds.checked = false;
    draftReaderEndpoint = endpoint;
  });
  byId("integrations-open").addEventListener("click", async () => {
    const current = ++settingsGeneration;
    lockSettings(true);
    settingsStatus.textContent = "Loading reader settings…";
    try {
      const data = await request("/api/rfid/settings", { cache: "no-store" });
      if (current !== settingsGeneration || !settingsDialog.open) return;
      populate(data);
      settingsStatus.textContent = data.message || "Reader settings are stored privately on the Chroma host.";
      lockSettings(false);
    } catch (error) { if (current === settingsGeneration) settingsStatus.textContent = error.message; }
  });
  settingsDialog.addEventListener("close", () => { settingsGeneration++; form.reset(); spoolmanNamespace = null; });
  settingsDialog.addEventListener("cancel", (event) => { if (settingsSaving) event.preventDefault(); });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (settingsSaving || byId("rfid-save").disabled || !integrationGate.begin()) return;
    const current = settingsGeneration;
    const body = Object.fromEntries(Object.entries(fields).map(([key, id]) => [key, byId(`rfid-${id}`).value.trim()]));
    body.broker_port = Number(body.broker_port);
    body.broker_password = byId("rfid-clear-password").checked ? null : byId("rfid-password").value || null;
    body.clear_password = byId("rfid-clear-password").checked;
    body.trust_spoolman_ids = trustSpoolmanIds.checked;
    if (body.trust_spoolman_ids) body.spoolman_namespace = spoolmanNamespace;
    settingsSaving = true;
    lockSettings(true);
    byId("integrations-close").disabled = true;
    settingsStatus.textContent = "Saving reader settings…";
    try {
      const data = await postJSON("/api/rfid/settings", body);
      if (current !== settingsGeneration || !settingsDialog.open) return;
      populate(data);
      settingsStatus.textContent = data.message || "Reader settings saved.";
    } catch (error) { if (current === settingsGeneration) settingsStatus.textContent = error.message; }
    finally {
      settingsSaving = false;
      integrationGate.end();
      if (current === settingsGeneration) { lockSettings(false); byId("integrations-close").disabled = false; }
    }
  });

  const currentSession = (candidate) => candidate && candidate === session && reader.open && editor.open && candidate.revision === editorRevision && candidate.slot === editSlot;
  async function poll(candidate) {
    if (!currentSession(candidate) || candidate.choosing) return;
    try {
      const identity = await request("/api/rfid/identity", { cache: "no-store" });
      if (!currentSession(candidate) || candidate.choosing) return;
      candidate.identity = identity;
      byId("rfid-status").textContent = identity.present && !identity.spool ? identity.resolution_message || "Unknown spool. Choose it manually from Spoolman." : identity.message || `Reader: ${identity.state}`;
      const spool = identity.state === "present" && identity.present ? identity.spool : null;
      byId("rfid-spool").replaceChildren(...(spool ? [inventoryDetails(spool)] : []));
      byId("rfid-use").disabled = !spool;
    } catch (error) {
      if (!currentSession(candidate) || candidate.choosing) return;
      candidate.identity = null;
      byId("rfid-spool").replaceChildren();
      byId("rfid-use").disabled = true;
      byId("rfid-status").textContent = error.message;
    } finally {
      if (currentSession(candidate) && !candidate.choosing) candidate.timer = setTimeout(() => poll(candidate), 1000);
    }
  }
  byId("choose-rfid").addEventListener("click", () => {
    session = { revision: editorRevision, slot: editSlot };
    byId("rfid-use").disabled = true;
    byId("rfid-status").textContent = "Reading desk scanner…";
    byId("rfid-spool").replaceChildren();
    reader.showModal();
    poll(session);
  });
  byId("rfid-use").addEventListener("click", async () => {
    const candidate = session;
    if (!currentSession(candidate) || candidate.choosing || !candidate.identity?.spool) return;
    const selected = candidate.identity;
    candidate.choosing = true;
    clearTimeout(candidate.timer);
    byId("rfid-use").disabled = true;
    try {
      const fresh = await request("/api/rfid/identity?refresh=true", { cache: "no-store" });
      if (!currentSession(candidate)) return;
      if (!fresh.present || fresh.state !== "present" || fresh.reading_id !== selected.reading_id || fresh.spool?.spool_scope_id !== selected.spool.spool_scope_id) throw new Error("Reader identity changed. Check the spool and select it again.");
      const inventory = fresh.spool;
      fillEditor({ name: inventory.name, manufacturer: inventory.manufacturer, material: inventory.material || "", ...inventory.palette_values, source: inventory.color_source, inventory });
      byId("save-catalogue").checked = false;
      reader.close();
      byId("measure-filament").focus();
    } catch (error) {
      if (currentSession(candidate)) {
        candidate.identity = null;
        byId("rfid-spool").replaceChildren();
        byId("rfid-status").textContent = error.message;
      }
    } finally {
      candidate.choosing = false;
      if (currentSession(candidate)) candidate.timer = setTimeout(() => poll(candidate), 1000);
    }
  });
  byId("rfid-close").addEventListener("click", () => reader.close());
  reader.addEventListener("close", () => { clearTimeout(session?.timer); session = undefined; });
  editor.addEventListener("close", () => { if (reader.open) reader.close(); });
  window.addEventListener("pagehide", () => { if (reader.open) reader.close(); });
  request("/api/config").then((config) => { byId("choose-rfid").hidden = !config.inventory_available; }).catch(() => {});
})();
