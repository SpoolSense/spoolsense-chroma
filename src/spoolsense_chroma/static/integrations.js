"use strict";

const integrationGate = {
  busy: false,
  begin() {
    if (this.busy) return false;
    this.busy = true;
    byId("integrations-close").disabled = true;
    return true;
  },
  end() { this.busy = false; byId("integrations-close").disabled = false; },
};

// Host integrations share the workbench's request and DOM helpers.
(() => {
  const dialog = byId("integrations-dialog");
  const rows = byId("printer-connections");
  const snapshots = byId("printer-snapshots");
  const review = byId("measurement-save-dialog");
  let generation = 0;
  let pending = false;
  let measurementsGeneration = 0;
  let measurementOffset = 0;
  let approval;
  let prepareGeneration = 0;
  let saving = false;
  let settingsReady = false;
  dialog.addEventListener("click", (event) => {
    if (integrationGate.busy) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  dialog.addEventListener("submit", (event) => {
    if (integrationGate.busy) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  dialog.addEventListener("cancel", (event) => { if (integrationGate.busy) event.preventDefault(); });

  function control(parent, title, type, value = "") {
    const label = element("label", "", title);
    const input = element(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") input.type = type;
    input.value = value;
    input.autocomplete = "off";
    label.append(input);
    parent.append(label);
    return input;
  }

  function connectionRow(connection = {}) {
    const row = element("fieldset", "integration-connection");
    row.append(element("legend", "", connection.name || "New printer"));
    const name = control(row, "Printer name", "text", connection.name || "");
    name.maxLength = 120;
    const providerLabel = element("label", "", "Inventory provider");
    const provider = element("select");
    for (const [value, title] of [["home_assistant", "Bambu / Home Assistant"], ["middleware", "Klipper / SpoolSense middleware"]]) {
      const option = element("option", "", title);
      option.value = value;
      provider.append(option);
    }
    provider.value = connection.provider || "home_assistant";
    providerLabel.append(provider);
    row.append(providerLabel);
    const url = control(row, "Service URL", "url", connection.url || "");
    url.placeholder = "https://service.example.invalid";
    const ha = element("div");
    const entities = control(ha, "Tray sensor entity IDs, one per line in physical slot order", "textarea", (connection.entities || []).join("\n"));
    const token = control(ha, "Home Assistant access token", "password");
    token.autocomplete = "new-password";
    token.placeholder = connection.auth_configured ? "Token configured; leave blank to retain" : "Long-lived access token";
    const clear = control(ha, "Clear saved token", "checkbox");
    clear.checked = false;
    row.append(ha);
    const visibility = () => { ha.hidden = provider.value !== "home_assistant"; };
    provider.addEventListener("change", visibility);
    visibility();
    const remove = element("button", "button secondary", "Remove connection");
    remove.type = "button";
    remove.addEventListener("click", () => row.remove());
    row.append(remove);
    row.readConnection = () => ({
      ...(connection.id ? { id: connection.id } : {}), name: name.value.trim(),
      provider: provider.value, url: url.value.trim(),
      entities: provider.value === "home_assistant" ? entities.value.split(/\s+/).filter(Boolean) : [],
      token: provider.value === "home_assistant" && !clear.checked ? token.value || null : null,
      clear_token: clear.checked,
    });
    rows.append(row);
  }

  function lockConnections(locked) {
    pending = locked;
    for (const input of rows.querySelectorAll("input, select, textarea, button")) input.disabled = locked;
    byId("printer-add").disabled = byId("printer-save").disabled = byId("integrations-close").disabled = locked;
  }

  function paletteIdentity(snapshot) {
    return JSON.stringify({ printer: snapshot.printer, status: snapshot.status, slots: (snapshot.slots || []).map((slot) => ({
      id: slot.id, position: slot.position, state: slot.state, spool_id: slot.spool_id,
      spool_scope_id: slot.spool_scope_id, material: slot.material, name: slot.filament_name || slot.name,
      palette_values: slot.palette_values, color_source: slot.color_source,
    })) });
  }

  function showConnections(connections) {
    rows.replaceChildren();
    snapshots.replaceChildren();
    for (const connection of connections) {
      connectionRow(connection);
      const section = element("section", "integration-snapshot");
      section.append(element("h4", "", connection.name));
      const refresh = element("button", "button secondary", "Read printer slots");
      refresh.type = "button";
      const result = element("div");
      refresh.addEventListener("click", async () => {
        const current = generation;
        refresh.disabled = true;
        result.textContent = "Reading slots…";
        try {
          const snapshot = await request(`/api/printers/${encodeURIComponent(connection.id)}/snapshot`, { cache: "no-store" });
          if (current !== generation || !dialog.open) return;
          result.replaceChildren(element("p", "form-help", snapshot.message));
          if (snapshot.fetched_at) result.append(element("p", "form-help", `Last sync: ${new Date(snapshot.fetched_at).toLocaleString()}`));
          const slots = snapshot.slots || [];
          const list = element("ol");
          for (const slot of slots) list.append(element("li", "", `${slot.position}: ${slot.name} — ${slot.state}${slot.filament_name ? ` · ${slot.filament_name}` : ""}${slot.palette_values?.hex ? ` · ${slot.palette_values.hex}` : ""}${slot.color_source ? ` · ${slot.color_source}` : ""}${slot.message ? ` · ${slot.message}` : ""}`));
          result.append(list);
          if (snapshot.staged?.length) result.append(element("p", "form-help", `Staged candidates (not loaded): ${snapshot.staged.map((item) => `${item.kind} · spool ${item.spool_id ?? "unknown"}`).join(", ")}`));
          const occupiedEnd = slots.findLastIndex((slot) => slot.state !== "empty") + 1;
          const paletteSlots = slots.slice(0, occupiedEnd);
          const usable = paletteSlots.length > 0 && paletteSlots.length <= maxFilaments && paletteSlots.every((slot, i) => slot.position === i + 1 && ["loaded", "last_known"].includes(slot.state) && /^#[0-9a-f]{6}$/i.test(slot.palette_values?.hex || ""));
          if (usable) {
            const apply = element("button", "button primary", "Replace palette with these slots");
            apply.type = "button";
            if (paletteSlots.length < slots.length) result.append(element("p", "form-help", `Use occupied slots 1–${paletteSlots.length}. Empty positions after them are omitted; occupied slot numbers stay the same.`));
            if (paletteSlots.some((slot) => slot.state === "last_known")) {
              const label = element("label", "checkbox", "I checked the last-known assignments against the spools physically loaded in these slots");
              const confirm = element("input");
              confirm.type = "checkbox";
              apply.disabled = true;
              confirm.addEventListener("change", () => { apply.disabled = !confirm.checked; });
              label.prepend(confirm);
              result.append(label);
            }
            apply.addEventListener("click", async () => {
              if (apply.disabled || !integrationGate.begin()) return;
              apply.disabled = true;
              try {
                const latest = await request(`/api/printers/${encodeURIComponent(connection.id)}/snapshot`, { cache: "no-store" });
                if (current !== generation || !dialog.open) return;
                if (paletteIdentity(latest) !== paletteIdentity(snapshot)) {
                  result.replaceChildren(element("p", "form-help", "Printer slots changed or expired. Read printer slots again and review them before replacing the palette."));
                  return;
                }
                const latestSlots = latest.slots.slice(0, occupiedEnd);
                const invalid = latestSlots.find((slot) => Array.from(slot.material || "Unknown").length > 80);
                if (invalid) {
                  result.replaceChildren(element("p", "form-help", `Slot ${invalid.position} has a material label longer than 80 characters. Correct it in the inventory provider or configure the palette manually. Your palette is unchanged.`));
                  return;
                }
                updatePalette(latestSlots.map((slot) => ({ ...slot.palette_values, name: slot.filament_name || slot.name, material: slot.material || "Unknown", manufacturer: "", source: slot.color_source, synthetic: false,
                  printer_slot: { connection_id: connection.id, slot_id: slot.id, position: slot.position, observed_at: slot.observed_at, fetched_at: latest.fetched_at, provider: connection.provider, spool_id: slot.spool_id, spool_scope_id: slot.spool_scope_id, state: slot.state },
                })));
                setStatus(`Palette loaded from ${connection.name}. Confirm the physical slot order before converting.`);
                dialog.close();
                // Return to the workbench so the replaced palette is visible.
                if (byId("settings-dialog").open) byId("settings-dialog").close();
              } catch (error) {
                if (current === generation && dialog.open) result.append(element("p", "form-help", error.message));
              } finally { apply.disabled = false; integrationGate.end(); }
            });
            result.append(apply);
          } else if (slots.length) {
            result.append(element("p", "form-help", "Automatic import needs consecutive known colors from slot 1, within the palette limit. Empty or unknown gaps are kept in place; configure the palette manually while any remain unresolved."));
          }
        } catch (error) {
          if (current === generation && dialog.open) result.textContent = error.message;
        } finally { refresh.disabled = false; }
      });
      section.append(refresh, result);
      snapshots.append(section);
    }
  }

  async function loadMeasurements(append = false) {
    const current = ++measurementsGeneration;
    const status = byId("measurement-sync-status");
    const list = byId("measurement-sync-list");
    const offset = append ? measurementOffset : 0;
    byId("measurement-more").disabled = true;
    status.textContent = "Loading approved measurements…";
    try {
      const data = await request(`/api/inventory/measurements?limit=25&offset=${offset}`, { cache: "no-store" });
      if (!dialog.open || current !== measurementsGeneration) return;
      if (!append) list.replaceChildren();
      for (const item of data.measurements) {
        const row = element("div", "integration-measurement");
        row.append(element("p", "", `Spool #${item.spool_id} · ${item.hex} · ${item.measured_at} · ${item.status}`));
        if (item.message) row.append(element("p", "form-help", item.message));
        const button = element("button", "button secondary", item.status === "saved" ? "Review saved measurement" : "Review and save to Spoolman");
        button.type = "button";
        button.addEventListener("click", () => prepareMeasurement(item.measurement_id, button));
        row.append(button);
        list.append(row);
      }
      measurementOffset = offset + data.measurements.length;
      byId("measurement-more").hidden = !data.has_more;
      status.textContent = measurementOffset ? "Readings remain available locally if Spoolman is offline." : "No approved hardware measurements for a Spoolman spool yet.";
    } catch (error) {
      if (current === measurementsGeneration && dialog.open) status.textContent = error.message;
    } finally {
      if (current === measurementsGeneration) byId("measurement-more").disabled = false;
    }
  }

  async function prepareMeasurement(id, button) {
    const current = generation;
    const attempt = ++prepareGeneration;
    button.disabled = true;
    try {
      const prepared = await postJSON(`/api/inventory/measurements/${encodeURIComponent(id)}/prepare`, {});
      if (!dialog.open || current !== generation || attempt !== prepareGeneration || review.open || integrationGate.busy) return;
      approval = prepared;
      byId("measurement-save-target").textContent = `Spoolman spool #${prepared.spool_id} · ${prepared.scope_id}`;
      const values = byId("measurement-save-values");
      values.replaceChildren();
      for (const [key, value] of Object.entries(prepared.values)) {
        values.append(element("dt", "", key), element("dd", "", `${JSON.stringify(value)}${key in prepared.current_values ? ` (previous: ${JSON.stringify(prepared.current_values[key])})` : ""}`));
      }
      byId("measurement-save-fields").textContent = prepared.missing_fields.length ? `Missing spool fields: ${prepared.missing_fields.map((field) => field.key).join(", ")}. Creating them changes the Spoolman spool field definitions.` : "All required spool fields exist. Saving changes only this spool's Chroma measurement fields.";
      byId("measurement-create-option").hidden = !prepared.missing_fields.length;
      byId("measurement-create-fields").checked = false;
      byId("measurement-create-fields").disabled = false;
      byId("measurement-save-status").textContent = prepared.already_saved ? "This measurement is already saved." : "Confirm the spool and values before saving.";
      byId("measurement-save-confirm").disabled = prepared.already_saved || Boolean(prepared.missing_fields.length);
      review.showModal();
    } catch (error) {
      if (current === generation && attempt === prepareGeneration) byId("measurement-sync-status").textContent = error.message;
    } finally { button.disabled = false; }
  }

  byId("measurement-create-fields").addEventListener("change", () => {
    byId("measurement-save-confirm").disabled = saving || !approval || approval.already_saved || (approval.missing_fields.length > 0 && !byId("measurement-create-fields").checked);
  });
  byId("measurement-save-confirm").addEventListener("click", async () => {
    if (!approval || saving || byId("measurement-save-confirm").disabled) return;
    saving = true;
    byId("measurement-save-confirm").disabled = byId("measurement-save-close").disabled = byId("measurement-create-fields").disabled = true;
    byId("measurement-save-status").textContent = "Saving approved measurement…";
    try {
      const result = await postJSON(`/api/inventory/measurements/${encodeURIComponent(approval.measurement_id)}/save`, { token: approval.token, create_missing_fields: byId("measurement-create-fields").checked });
      byId("measurement-save-status").textContent = result.message;
      await loadMeasurements();
    } catch (error) {
      byId("measurement-save-status").textContent = `${error.message} The approved measurement remains local. Close this review and prepare it again to retry.`;
    } finally {
      saving = false;
      byId("measurement-save-close").disabled = false;
    }
  });
  byId("measurement-save-close").addEventListener("click", () => { if (!saving) review.close(); });
  review.addEventListener("cancel", (event) => { if (saving) event.preventDefault(); });
  review.addEventListener("close", () => { approval = undefined; prepareGeneration++; });
  byId("measurement-refresh").addEventListener("click", () => loadMeasurements());
  byId("measurement-more").addEventListener("click", () => loadMeasurements(true));
  byId("printer-add").addEventListener("click", () => connectionRow());
  byId("printer-save").addEventListener("click", async () => {
    if (pending || !settingsReady || !integrationGate.begin()) return;
    const connections = [...rows.children].map((row) => row.readConnection());
    lockConnections(true);
    try {
      const data = await postJSON("/api/printers/settings", { connections });
      showConnections(data.connections);
      byId("printer-settings-status").textContent = data.message || "Printer connections saved.";
    } catch (error) { byId("printer-settings-status").textContent = error.message; }
    finally { lockConnections(false); integrationGate.end(); }
  });
  byId("integrations-open").addEventListener("click", async () => {
    const current = ++generation;
    settingsReady = false;
    dialog.showModal();
    rows.replaceChildren();
    snapshots.replaceChildren();
    byId("printer-settings-status").textContent = "Loading connections…";
    lockConnections(true);
    loadMeasurements();
    try {
      const data = await request("/api/printers/settings", { cache: "no-store" });
      if (current !== generation || !dialog.open) return;
      showConnections(data.connections);
      settingsReady = true;
      byId("printer-settings-status").textContent = data.message || "One middleware connection per Klipper printer. Bambu printers use ordered Home Assistant tray sensors.";
    } catch (error) { if (current === generation) byId("printer-settings-status").textContent = error.message; }
    finally {
      if (current === generation) {
        lockConnections(false);
        byId("printer-add").disabled = byId("printer-save").disabled = !settingsReady;
      }
    }
  });
  byId("integrations-close").addEventListener("click", () => { if (!pending) dialog.close(); });
  dialog.addEventListener("cancel", (event) => { if (pending) event.preventDefault(); });
  dialog.addEventListener("close", () => { generation++; measurementsGeneration++; rows.replaceChildren(); snapshots.replaceChildren(); });
  request("/api/config").then((config) => { byId("integrations-open").hidden = !config.inventory_available; }).catch(() => {});
})();
