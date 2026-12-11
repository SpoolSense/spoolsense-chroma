"""Identify Nix USB serial candidates from operating system metadata."""

import hashlib
import re

_NIX_BRAND = re.compile(r"\bnix\s*(?:sensors?|mini\s*3)\b", re.IGNORECASE)
# Confirmed with DeviceType.fromVid in the official macOS SDK 4.2.3.
_MINI3_USB_ID = (0x2AF6, 0x000A)


class NixDiscoveryUnavailable(RuntimeError):
    """USB serial metadata is unavailable to this process."""


def _is_nix_candidate(port) -> bool:
    vid = getattr(port, "vid", None)
    pid = getattr(port, "pid", None)
    if any(type(value) is not int or not 0 <= value <= 0xFFFF for value in (vid, pid)):
        return False
    if (vid, pid) == _MINI3_USB_ID:
        return True
    return any(
        isinstance(value, str) and _NIX_BRAND.search(value)
        for value in (
            getattr(port, "manufacturer", None),
            getattr(port, "product", None),
        )
    )


def discover_nix_usb(*, show_paths: bool = False) -> list[dict[str, str]]:
    """Return USB candidates without opening ports or reading device serial numbers."""
    try:
        from serial.tools import list_ports
    except ImportError:
        raise NixDiscoveryUnavailable(
            "Nix USB discovery requires pyserial. Install the nix extra (uv sync --extra nix)."
        ) from None

    paths = set()
    try:
        for port in list_ports.comports():
            path = getattr(port, "device", None)
            if isinstance(path, str) and path.strip() and _is_nix_candidate(port):
                paths.add(path)
    except (OSError, ImportError):
        raise NixDiscoveryUnavailable(
            "Could not enumerate USB serial devices"
        ) from None

    candidates = []
    for path in sorted(paths):
        candidate = {
            "id": hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[
                :24
            ],
            "transport": "usb",
            "status": "candidate",
        }
        if show_paths:
            candidate["path"] = path
        candidates.append(candidate)
    return candidates


def nix_usb_status(*, show_paths: bool = False) -> dict:
    return {
        "transport": "usb",
        "capture": {
            "available": False,
            "reason": "Experimental USB capture is not enabled in the web workbench",
        },
        "devices": discover_nix_usb(show_paths=show_paths),
    }
