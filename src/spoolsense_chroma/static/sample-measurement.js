(() => {
  const field = id => document.getElementById(`sample-measurement-${id}`);
  const dialog = field("dialog");
  let session;
  let measurement;

  async function request(path, options) {
    const response = await fetch(`/api/${path}`, { cache: "no-store", ...options });
    const body = await response.json();
    if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "The measurement request failed.");
    return body;
  }
  function isCurrent(value) { return session === value && dialog.open; }
  function render() {
    field("capture").disabled = !session?.deviceId || session.busy;
    field("capture").textContent = measurement ? "Measure again" : "Measure";
    field("result").hidden = !measurement;
    if (measurement) {
      field("hex").textContent = measurement.hex;
      field("swatch").style.backgroundColor = measurement.hex;
      field("lab").textContent = `Measured CIELAB (D65 / 2°): ${measurement.lab.map(v => v.toFixed(2)).join(", ")}`;
      field("time").textContent = `Nix Mini 3 · M2 · ${new Date(measurement.measured_at).toLocaleString()}`;
    }
  }
  field("open").addEventListener("click", async () => {
    if (dialog.open) return;
    const value = { busy: true };
    session = value;
    field("hardware").hidden = true;
    field("status").textContent = "Checking the selected Nix…";
    dialog.showModal();
    render();
    try {
      const selection = await request("hardware/settings");
      if (!isCurrent(value)) return;
      if (!selection.enabled || selection.source !== "nix" || !selection.device_id) {
        field("hardware").hidden = false;
        field("status").textContent = "Select and enable a Nix in Settings → Hardware to measure printed coupons. TD1S measures loose filament.";
        return;
      }
      const result = await request("nix/devices");
      if (!isCurrent(value)) return;
      if (result.capture.available && result.devices.some(d => d.id === selection.device_id)) {
        value.deviceId = selection.device_id;
        field("status").textContent = "Nix ready. Position the coupon, then click Measure.";
      } else {
        field("hardware").hidden = false;
        field("status").textContent = "The selected Nix is unavailable. Reconnect it and check Settings → Hardware.";
      }
    } catch (error) {
      if (isCurrent(value)) {
        field("status").textContent = error.message;
        field("hardware").hidden = false;
      }
    } finally {
      if (isCurrent(value)) { value.busy = false; render(); }
    }
  });
  field("capture").addEventListener("click", async () => {
    const value = session;
    if (!isCurrent(value) || field("capture").disabled) return;
    value.busy = true;
    render();
    field("status").textContent = measurement
      ? "Measuring… The previous reading remains below until the new reading is ready."
      : "Measuring. Keep the Nix flat against the coupon…";
    let capture;
    try {
      capture = await request("nix/captures", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device_id: value.deviceId, label: "Printed coupon" }),
      });
      if (!isCurrent(value)) return;
      measurement = capture.measurement;
      field("status").textContent = "Measurement complete.";
      render();
    } catch (error) {
      if (isCurrent(value)) field("status").textContent = `${error.message}${measurement ? " The previous reading is still shown below." : ""}`;
    } finally {
      // Keep the displayed reading, but release the temporary server capture.
      if (capture?.capture_token) {
        await request(`nix/captures/${capture.capture_id}/discard`, {
          method: "POST", headers: { "X-Chroma-Nix-Token": capture.capture_token },
        }).catch(() => {});
      }
      if (isCurrent(value)) { value.busy = false; render(); }
    }
  });
  field("close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { if (!dialog.open) session = undefined; });
  field("hardware").addEventListener("click", () => {
    dialog.close();
    document.getElementById("hardware-settings").click();
  });
  field("download").addEventListener("click", () => {
    if (!measurement) return;
    const blob = new Blob([JSON.stringify({ schema_version: 1, measurements: [measurement] }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "chroma-coupon-measurement.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
})();
