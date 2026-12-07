"use strict";

(() => {
  const dialog = byId("integrations-dialog");
  const rows = byId("inline-mappings");
  const status = byId("inline-status");
  let generation = 0;
  let devices = [];
  let connections = [];
  let saving = false;
  let ready = false;

  function select(parent, title, options, selected) {
    const label = element("label", "", title);
    const input = element("select");
    for (const [id, name] of [["", "Select…"], ...options]) {
      const option = element("option", "", name);
      option.value = id;
      input.append(option);
    }
    if (selected && !options.some(([id]) => id === selected)) {
      const option = element("option", "", `${selected} (currently unavailable)`);
      option.value = selected;
      input.append(option);
    }
    input.value = selected || "";
    label.append(input);
    parent.append(label);
    return input;
  }

  function add(mapping = {}) {
    const row = element("fieldset", "integration-connection");
    const device = select(row, "Inline TD1S device", devices.map((entry) => [entry.id, entry.label]), mapping.device_id);
    const connection = select(row, "Printer connection", connections.map((entry) => [entry.id, entry.name]), mapping.connection_id);
    const holder = element("div");
    let slot = select(holder, "Physical slot", [], mapping.slot_id);
    row.append(holder);
    const help = element("p", "form-help");
    row.append(help);
    let loadGeneration = 0;
    async function slots(selected = "") {
      const attempt = ++loadGeneration;
      const current = generation;
      holder.replaceChildren();
      slot = select(holder, "Physical slot", [], selected);
      if (!connection.value) return;
      slot.disabled = true;
      try {
        const data = await request(`/api/printers/${encodeURIComponent(connection.value)}/snapshot`, { cache: "no-store" });
        if (current !== generation || attempt !== loadGeneration || !row.isConnected) return;
        holder.replaceChildren();
        slot = select(holder, "Physical slot", data.slots.map((entry) => [entry.id, `${entry.position}: ${entry.name} · ${entry.state}`]), selected);
        slot.disabled = saving;
        help.textContent = data.message;
      } catch (error) {
        if (current === generation && attempt === loadGeneration) help.textContent = error.message;
      }
    }
    connection.addEventListener("change", () => slots());
    const remove = element("button", "button secondary", "Remove mapping");
    remove.type = "button";
    remove.addEventListener("click", () => row.remove());
    row.append(remove);
    row.readMapping = () => ({ device_id: device.value, connection_id: connection.value, slot_id: slot.value });
    rows.append(row);
    if (mapping.connection_id) slots(mapping.slot_id);
  }
  function lock(locked) {
    for (const input of rows.querySelectorAll("select, button")) input.disabled = locked;
    byId("inline-add").disabled = byId("inline-save").disabled = locked;
  }
  byId("integrations-open").addEventListener("click", async () => {
    const current = ++generation;
    ready = false;
    rows.replaceChildren();
    lock(true);
    status.textContent = "Loading inline mappings…";
    try {
      const [settings, hardware, printers] = await Promise.all([
        request("/api/scanner/settings", { cache: "no-store" }), request("/api/scanner", { cache: "no-store" }), request("/api/printers/settings", { cache: "no-store" }),
      ]);
      if (current !== generation || !dialog.open) return;
      devices = hardware.devices;
      connections = printers.connections;
      for (const mapping of settings.mappings) add(mapping);
      status.textContent = hardware.available ? "Save printer connections first; reopen this dialog to refresh the choices." : hardware.message;
      ready = true;
      lock(false);
    } catch (error) { if (current === generation) status.textContent = error.message; }
  });
  byId("inline-add").addEventListener("click", () => { if (ready && !saving) add(); });
  byId("inline-save").addEventListener("click", async () => {
    if (!ready || saving) return;
    const mappings = [...rows.children].map((row) => row.readMapping());
    if (mappings.some((entry) => !entry.device_id || !entry.connection_id || !entry.slot_id)) { status.textContent = "Select a device, printer and physical slot for every mapping."; return; }
    if (!integrationGate.begin()) return;
    saving = true;
    lock(true);
    byId("integrations-close").disabled = true;
    try {
      await postJSON("/api/scanner/settings", { mappings });
      status.textContent = "Inline mappings saved. Select inline mode when measuring to use the verified loaded spool.";
    } catch (error) { status.textContent = error.message; }
    finally { saving = false; lock(false); integrationGate.end(); }
  });
  dialog.addEventListener("cancel", (event) => { if (saving) event.preventDefault(); });
  dialog.addEventListener("close", () => { generation++; ready = false; rows.replaceChildren(); });
})();
