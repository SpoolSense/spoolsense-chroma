"use strict";

window.ChromaColorWheel = function ({ wheel, marker, brightness, valueLabel, preview, onChange }) {
  let hue = 0, saturation = 0, value = 1, emitting = false, selected = false;
  const clamp = (number, min, max) => Math.max(min, Math.min(max, number));

  function hex(v = value) {
    const chroma = v * saturation;
    const sector = hue / 60;
    const x = chroma * (1 - Math.abs(sector % 2 - 1));
    const channels = [[chroma, x, 0], [x, chroma, 0], [0, chroma, x],
      [0, x, chroma], [x, 0, chroma], [chroma, 0, x]][Math.floor(sector) % 6];
    return "#" + channels.map(channel => Math.round((channel + v - chroma) * 255)
      .toString(16).padStart(2, "0")).join("").toUpperCase();
  }

  function render() {
    const color = hex();
    const angle = hue * Math.PI / 180;
    marker.hidden = !selected;
    marker.style.left = `${50 + 50 * saturation * Math.cos(angle)}%`;
    marker.style.top = `${50 + 50 * saturation * Math.sin(angle)}%`;
    wheel.style.setProperty("--wheel-darkness", String(1 - value));
    wheel.setAttribute("aria-valuenow", String(Math.round(hue) % 360));
    wheel.setAttribute("aria-valuetext", selected ? `${color}; hue ${Math.round(hue)} degrees, saturation ${Math.round(saturation * 100)} percent` : "No color selected");
    brightness.value = String(Math.round(value * 100));
    brightness.style.setProperty("--bright-color", hex(1));
    valueLabel.textContent = `${Math.round(value * 100)}%`;
    preview.style.backgroundColor = selected ? color : "";
    preview.setAttribute("aria-label", selected ? `Selected color ${color}` : "No color selected");
    return color;
  }

  function emit() {
    selected = true;
    const color = render();
    emitting = true;
    try { onChange(color); } finally { emitting = false; }
  }

  function point(event) {
    const bounds = wheel.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width * 2 - 1;
    const y = (event.clientY - bounds.top) / bounds.height * 2 - 1;
    saturation = clamp(Math.hypot(x, y), 0, 1);
    if (saturation > 0.001) hue = (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
    emit();
  }

  let pointer;
  wheel.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    wheel.focus({ preventScroll: true });
    pointer = event.pointerId;
    wheel.setPointerCapture(pointer);
    point(event);
  });
  wheel.addEventListener("pointermove", event => { if (event.pointerId === pointer) point(event); });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
    wheel.addEventListener(name, event => { if (event.pointerId === pointer) pointer = undefined; });
  }
  wheel.addEventListener("keydown", event => {
    const step = event.shiftKey ? 10 : 1;
    if (event.key === "ArrowLeft") hue = (hue - step + 360) % 360;
    else if (event.key === "ArrowRight") hue = (hue + step) % 360;
    else if (event.key === "ArrowUp") saturation = clamp(saturation + step / 100, 0, 1);
    else if (event.key === "ArrowDown") saturation = clamp(saturation - step / 100, 0, 1);
    else if (event.key === "Home") hue = 0;
    else if (event.key === "End") hue = 359;
    else return;
    event.preventDefault();
    emit();
  });
  brightness.addEventListener("input", () => {
    value = clamp(brightness.valueAsNumber / 100, 0, 1);
    emit();
  });

  return {
    setColor(color) {
      if (emitting) return;
      selected = /^#[0-9a-f]{6}$/i.test(color);
      if (!selected) {
        hue = saturation = 0;
        value = 1;
        render();
        return;
      }
      const [r, g, b] = [1, 3, 5].map(index => parseInt(color.slice(index, index + 2), 16) / 255);
      value = Math.max(r, g, b);
      const difference = value - Math.min(r, g, b);
      saturation = value ? difference / value : 0;
      if (difference) {
        const sector = value === r ? (g - b) / difference : value === g ? (b - r) / difference + 2 : (r - g) / difference + 4;
        hue = (sector * 60 + 360) % 360;
      }
      render();
    },
  };
};
