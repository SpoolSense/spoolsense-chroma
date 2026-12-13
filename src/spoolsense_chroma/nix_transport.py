"""Experimental Mini 3 USB capture, independent of the vendor runtime.

Session initialization is bundled, with optional local overrides.
Captures do not alter device calibration, settings, or saved filament colors.
"""

import hashlib
import math
import os
import re
import struct
import threading
import time
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

_LOCK = threading.Lock()
_USB_ID = (0x2AF6, 0x000A)


class NixCaptureError(RuntimeError):
    """A capture could not complete safely."""


def load_initialization(*, data_dir: Path | None = None, override: Path | None = None) -> bytes:
    """Load an explicit override, a legacy local file, or the bundled command."""
    configured = os.environ.get("CHROMA_NIX_SESSION_FILE")
    source = override or (Path(configured) if configured else None)
    try:
        if source is None and data_dir is not None:
            local = data_dir / "nix-session.bin"
            if local.exists() or local.is_symlink():
                source = local
        if source is None:
            source = files("spoolsense_chroma").joinpath("nix-session.bin")
        with source.open("rb") as stream:
            packet = stream.read(22)
    except OSError:
        raise NixCaptureError("Could not read Nix USB initialization data.") from None
    if len(packet) != 21 or packet[0] != 0xF0:
        raise NixCaptureError("Invalid Nix USB initialization data.")
    return packet


def _exchange(port, command: bytes, count: int | None = None) -> bytes:
    if port.in_waiting:
        raise NixCaptureError("Unexpected pending Nix data; reconnect the device.")
    if port.write(command) != len(command):
        raise NixCaptureError("Incomplete Nix USB write.")
    deadline = time.monotonic() + 5
    idle_deadline = deadline
    target = count if count is not None else 128
    result = bytearray()
    while time.monotonic() < min(deadline, idle_deadline) and len(result) < target:
        block = port.read(min(target - len(result), max(1, port.in_waiting)))
        if block:
            result.extend(block)
            if count is None:
                idle_deadline = time.monotonic() + 0.25
    if not result or (count is not None and len(result) != count):
        raise NixCaptureError("Nix USB response timed out or was incomplete.")
    if count is None and len(result) == target:
        raise NixCaptureError("Nix USB response exceeded its size limit.")
    if count is not None:
        # Buffered-byte counts cannot detect a trailer still in transit. Require
        # a quiet interval; each read is also bounded by the serial timeout.
        quiet_deadline = time.monotonic() + 0.25
        while time.monotonic() < quiet_deadline:
            if port.read(1):
                raise NixCaptureError(
                    "Unexpected trailing Nix data; reconnect the device."
                )
    return bytes(result)


def decode_m2_payload(payload: bytes) -> tuple[float, ...]:
    """Decode the 31 little-endian floats returned by the M2 read command.

    This is the device's color reconstruction, not a claim that Mini 3 provides
    independently measured spectral reflectance at 31 wavelengths.
    """
    if len(payload) != 124:
        raise NixCaptureError("Invalid Nix measurement length.")
    values = struct.unpack("<31f", payload)
    if not all(math.isfinite(value) for value in values):
        raise NixCaptureError("Nix returned non-finite measurement values.")
    return values


def color_from_m2_payload(payload: bytes, illuminant: str = "D65") -> dict:
    """Independently integrate the response using CIE 1931 2 degree functions."""
    if illuminant not in {"D50", "D65"}:
        raise ValueError("Choose D50 or D65.")
    import colour
    import numpy as np

    values = decode_m2_payload(payload)
    cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
    white = colour.CCS_ILLUMINANTS["CIE 1931 2 Degree Standard Observer"][illuminant]
    distribution = colour.SpectralDistribution(dict(zip(range(400, 701, 10), values)))
    xyz = (
        colour.sd_to_XYZ(
            distribution, cmfs, colour.SDS_ILLUMINANTS[illuminant], method="ASTM E308"
        )
        / 100
    )
    lab = colour.XYZ_to_Lab(xyz, white)
    if not all(math.isfinite(float(value)) for value in (*xyz, *lab)):
        raise NixCaptureError("Nix color conversion returned invalid coordinates.")
    rgb = np.clip(colour.XYZ_to_sRGB(xyz, illuminant=white), 0, 1)
    return {
        "illuminant": illuminant,
        "observer_degrees": 2,
        "mode": "M2",
        "lab": list(map(float, lab)),
        "xyz": list(map(float, xyz)),
        "hex": "#" + "".join(f"{round(float(value) * 255):02X}" for value in rgb),
        "experimental": True,
    }


def capture_mini3(
    session_initialization: bytes, *, device_id: str | None = None
) -> dict:
    """Capture once, requiring an exact Mini 3 USB ID and exclusive serial access.

    Only session initialization, firmware read, scan, and result-read commands
    are supported. No settings, calibration, or firmware-write commands exist.
    The caller supplies the bundled command or an explicit local override.
    """
    if os.environ.get("CHROMA_PUBLIC") == "1":
        raise NixCaptureError("Nix capture is disabled in public mode.")
    if (
        not isinstance(session_initialization, bytes)
        or len(session_initialization) != 21
        or session_initialization[0] != 0xF0
    ):
        raise NixCaptureError("Invalid local Nix session initialization.")
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        raise NixCaptureError("Install the nix extra to use Nix USB capture.") from None
    if not _LOCK.acquire(blocking=False):
        raise NixCaptureError("A Nix capture is already running.")
    port = None
    try:
        candidates = {}
        for item in list_ports.comports():
            if (getattr(item, "vid", None), getattr(item, "pid", None)) != _USB_ID:
                continue
            path = getattr(item, "device", None)
            if not isinstance(path, str) or not path.strip():
                continue
            identifier = hashlib.sha256(
                path.encode("utf-8", "surrogatepass")
            ).hexdigest()[:24]
            if device_id is None or device_id == identifier:
                candidates[path] = identifier
        if len(candidates) != 1:
            raise NixCaptureError("Select exactly one connected Nix Mini 3 USB device.")
        path = next(iter(candidates))
        port = serial.Serial(
            port=None, baudrate=115200, timeout=0.1, write_timeout=1, exclusive=True
        )
        port.dtr = True
        port.rts = True
        port.port = path
        port.open()
        time.sleep(0.25)
        reply = _exchange(port, session_initialization, 1)
        if reply[0] not in {1, 2}:
            raise NixCaptureError("Nix rejected the USB session initialization.")
        firmware = _exchange(port, bytes.fromhex("a0 03 c0"))
        if not re.fullmatch(rb"F[0-9]+(?:\.[0-9]+){1,3}\x00", firmware):
            raise NixCaptureError("Unrecognized Nix firmware response.")
        status = _exchange(port, b"\xc0", 1)[0]
        if status != 1:
            reasons = [
                label
                for mask, label in (
                    (2, "LED analog saturation"),
                    (4, "LED digital saturation"),
                    (8, "sensor saturation"),
                    (16, "ambient light"),
                    (32, "low power"),
                )
                if status & mask
            ]
            detail = ", ".join(reasons) or "scan incomplete or unknown status"
            raise NixCaptureError(f"Nix measurement rejected: {detail}.")
        settings = _exchange(port, b"\xc5", 3)
        temperatures = _exchange(port, b"\xc4\x00")
        if len(temperatures) < 2 or len(temperatures) % 2:
            raise NixCaptureError("Invalid Nix temperature response.")
        payload = _exchange(port, b"\xc1\x02", 124)
        decode_m2_payload(payload)
        return {
            "captured_at": datetime.now(UTC).isoformat(),
            "source": "nix-mini3-usb-experimental",
            "firmware": firmware[:-1].decode("ascii"),
            "mode": "M2",
            "device_status": status,
            "scan_settings": list(settings),
            "temperature_payload_hex": temperatures.hex(),
            "measurement_payload_hex": payload.hex(),
            "colors": {
                ref: color_from_m2_payload(payload, ref) for ref in ("D50", "D65")
            },
        }
    except (OSError, serial.SerialException):
        raise NixCaptureError(
            "Nix USB access failed. Close other connections and check device permissions."
        ) from None
    finally:
        try:
            if port is not None:
                port.close()
        except OSError:
            pass
        finally:
            _LOCK.release()
