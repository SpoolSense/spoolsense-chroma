/* Host-owned corrections for device-reported color and transmission distance. */
(() => {
  const get = (name) => document.getElementById(`device-calibration-${name}`);
  const dialog = get("dialog");
  const fields = get("fields");
  let profiles = [], candidate = null, body = null, generation = 0, activeCapture = null;
  const status = (message) => { get("status").textContent = message; };
  function invalidate() {
    candidate = body = null;
    get("save").disabled = true;
    get("results").replaceChildren();
  }
  function scannerOptions() {
    if (byId("scanner-calibration").disabled) return;
    const select = byId("scanner-calibration");
    select.replaceChildren(new Option("None: use device-reported readings", ""));
    for (const p of profiles.filter((p) => p.input.device_id === byId("scanner-device").value)) {
      select.add(new Option(`${p.input.name}${p.simulated ? " (simulation)" : ""}`, p.id));
    }
    byId("scanner-calibration-confirm").checked = false;
    byId("scanner-calibration-confirm-row").hidden = true;
    byId("scanner-calibration-setup").textContent = "";
  }
  async function loadProfiles() {
    profiles = await request("/api/scanner/calibrations", { cache: "no-store" });
    get("saved").replaceChildren(new Option("Select a profile to export", ""));
    for (const p of profiles) get("saved").add(new Option(`${p.input.name}${p.simulated ? " (simulation)" : ""}`, p.id));
    get("export").disabled = true;
    scannerOptions();
  }
  document.addEventListener("scanner-devices-updated", () => {
    loadProfiles().catch((error) => { byId("scanner-calibration-setup").textContent = error.message; });
  });
  byId("scanner-device").addEventListener("change", scannerOptions);
  byId("scanner-calibration").addEventListener("change", () => {
    const profile = profiles.find((p) => p.id === byId("scanner-calibration").value);
    byId("scanner-calibration-confirm").checked = false;
    byId("scanner-calibration-confirm-row").hidden = !profile;
    byId("scanner-calibration-setup").textContent = profile ? `${profile.input.device_setup}. Reference: ${profile.input.reference_source}. Applies only within the fitted range.` : "";
  });
  function addSample(role = "fit") {
    if (get("samples").children.length >= 24) return;
    const row = document.createElement("fieldset");
    const legend = document.createElement("legend");
    legend.textContent = "Reference sample";
    row.append(legend);
    function input(label, key, type = "text") {
      const wrapper = document.createElement("label");
      wrapper.textContent = label;
      const control = document.createElement("input");
      control.type = type;
      control.dataset.key = key;
      if (type === "number") { control.min = "0"; control.max = "10000"; control.step = "any"; }
      else control.maxLength = key.includes("hex") ? 7 : 256;
      wrapper.append(control); row.append(wrapper);
      return control;
    }
    input("Sample label", "label").required = true;
    const usage = document.createElement("label");
    usage.textContent = "Sample role";
    const select = document.createElement("select"); select.dataset.key = "role";
    select.add(new Option("Fit", "fit")); select.add(new Option("Validation (not fitted)", "validation")); select.value = role;
    usage.append(select); row.append(usage);
    input("Device-reported hex", "observed_hex").readOnly = true;
    input("Device-reported TD (mm)", "observed_td_mm", "number").readOnly = true;
    input("Known reference hex", "reference_hex");
    input("Known reference TD (mm)", "reference_td_mm", "number");
    const capture = document.createElement("button"); capture.type = "button"; capture.className = "button secondary"; capture.textContent = "Capture sample";
    capture.addEventListener("click", () => captureSample(row)); row.append(capture);
    const remove = document.createElement("button"); remove.type = "button"; remove.className = "button secondary"; remove.textContent = "Remove sample";
    remove.addEventListener("click", () => { row.remove(); invalidate(); }); row.append(remove);
    get("samples").append(row);
    invalidate();
  }
  const value = (row, key) => row.querySelector(`[data-key="${key}"]`);
  async function captureCall(capture, action = "") {
    return request(`/api/scanner/captures/${encodeURIComponent(capture.id)}${action}`, {
      method: action ? "POST" : "GET", headers: { "X-Chroma-Scanner-Token": capture.token }, cache: "no-store",
    });
  }
  async function captureSample(row) {
    if (fields.disabled || !get("device").value) return;
    invalidate(); fields.disabled = true;
    const current = ++generation;
    let capture;
    value(row, "observed_hex").value = "";
    value(row, "observed_td_mm").value = "";
    status("Insert or reinsert the reference sample for three readings. No Chroma correction is applied.");
    try {
      capture = await postJSON("/api/scanner/captures", { device_id: get("device").value, scope_id: "local:device-calibration-reference" });
      if (generation !== current) { await captureCall(capture, "/cancel"); return; }
      activeCapture = capture;
      while (generation === current && dialog.open) {
        const snapshot = await captureCall(capture);
        if (generation !== current) return;
        if (snapshot.state === "complete") {
          if (snapshot.result.stability !== "stable") throw new Error("Unstable sample; reposition it and capture again.");
          value(row, "observed_hex").value = snapshot.result.hex;
          value(row, "observed_td_mm").value = snapshot.result.td_mm;
          status(snapshot.simulated ? "SIMULATED reading captured. This profile is only for software testing." : "Device-reported sample captured. Enter the independently known reference values.");
          return;
        }
        if (snapshot.state !== "running") throw new Error(snapshot.message);
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
    } catch (error) {
      if (generation === current) status(error.message);
    } finally {
      if (capture) captureCall(capture, "/cancel").catch(() => {});
      if (generation === current) { activeCapture = null; fields.disabled = false; }
    }
  }
  get("open").addEventListener("click", async () => {
    dialog.showModal(); fields.disabled = true;
    const current = ++generation;
    status("Loading devices and profiles…");
    try {
      const [discovery] = await Promise.all([request("/api/scanner"), loadProfiles()]);
      if (generation !== current) return;
      const selected = get("device").value;
      get("device").replaceChildren(new Option("Select a device", ""));
      for (const d of discovery.devices) get("device").add(new Option(d.label, d.id));
      get("device").value = selected;
      if (!get("device").value && discovery.devices.length === 1) get("device").value = discovery.devices[0].id;
      // A changed device must never inherit reference observations.
      if (selected && selected !== get("device").value) resetObservations();
      status(discovery.simulated ? "SIMULATION: profiles built here cannot calibrate a physical device." : "Ready. Record the device setup and reference source before capturing samples.");
    } catch (error) { if (generation === current) status(error.message); }
    finally { if (generation === current) fields.disabled = false; }
  });
  function resetObservations() {
    invalidate();
    for (const row of get("samples").children) {
      value(row, "observed_hex").value = "";
      value(row, "observed_td_mm").value = "";
    }
  }
  get("device").addEventListener("change", resetObservations);
  get("add").addEventListener("click", () => addSample());
  fields.addEventListener("input", invalidate);
  fields.addEventListener("change", invalidate);
  get("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (fields.disabled) return;
    invalidate();
    body = {
      name: get("name").value, device_id: get("device").value, device_setup: get("setup").value,
      reference_source: get("source").value, color: get("color").checked, td: get("td").checked,
      samples: [...get("samples").children].map((row) => ({
        label: value(row, "label").value, role: value(row, "role").value,
        observed_hex: value(row, "observed_hex").value,
        observed_td_mm: value(row, "observed_td_mm").value === "" ? null : Number(value(row, "observed_td_mm").value),
        reference_hex: value(row, "reference_hex").value || null,
        reference_td_mm: value(row, "reference_td_mm").value === "" ? null : Number(value(row, "reference_td_mm").value),
      })),
    };
    fields.disabled = true; const current = ++generation;
    try {
      const result = await postJSON("/api/scanner/calibrations/preview", body);
      if (generation !== current) return;
      candidate = result;
      const table = document.createElement("table");
      const head = table.createTHead().insertRow();
      for (const text of ["Sample", "Role", "Color error before → after (ΔE00)", "TD error before → after (mm)"]) {
        const th = document.createElement("th"); th.textContent = text; head.append(th);
      }
      const rows = table.createTBody();
      const pair = (a, b) => a == null ? "Not corrected" : `${a.toFixed(3)} → ${b.toFixed(3)}`;
      for (const r of result.evaluation) {
        const tr = rows.insertRow();
        for (const text of [r.label, r.role, pair(r.before_delta_e, r.after_delta_e), pair(r.before_td_error_mm, r.after_td_error_mm)]) tr.insertCell().textContent = text;
      }
      get("results").replaceChildren(table);
      get("save").disabled = !result.eligible;
      status(`${result.simulated ? "SIMULATION. " : ""}${result.eligible ? "Validation did not worsen. Review the results before saving." : "Validation worsened. This profile cannot be saved."} These comparisons do not certify accuracy beyond your reference samples.`);
    } catch (error) { if (generation === current) status(error.message); }
    finally { if (generation === current) fields.disabled = false; }
  });
  get("save").addEventListener("click", async () => {
    if (!candidate || get("save").disabled) return;
    const current = ++generation; fields.disabled = true; get("save").disabled = true;
    try {
      const saved = await postJSON("/api/scanner/calibrations", body);
      if (generation !== current) return;
      await loadProfiles();
      if (generation !== current) return;
      get("saved").value = saved.id; get("export").disabled = false;
      status("Profile saved on the Chroma host. Select it in Measure filament and confirm the device setup to use it.");
    } catch (error) { if (generation === current) { status(error.message); get("save").disabled = false; } }
    finally { if (generation === current) fields.disabled = false; }
  });
  get("saved").addEventListener("change", () => { get("export").disabled = !get("saved").value; });
  get("export").addEventListener("click", () => {
    const profile = profiles.find((p) => p.id === get("saved").value);
    if (profile) downloadBlob(new Blob([JSON.stringify(profile, null, 2)], { type: "application/json" }), "chroma-device-calibration.json");
  });
  get("close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    ++generation; fields.disabled = false; invalidate();
    if (activeCapture) captureCall(activeCapture, "/cancel").catch(() => {});
    activeCapture = null;
  });
  for (const role of ["fit", "fit", "fit", "validation"]) addSample(role);
})();
