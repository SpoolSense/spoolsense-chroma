"""Read physical printer slots in provider order."""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Literal

import httpx

from .printer_settings import PrinterConnection

_MAX_TRAY_RESPONSE_BYTES = 64 * 1024
_TRAY_STALE_AFTER = timedelta(minutes=15)
_CLOCK_TOLERANCE = timedelta(seconds=60)
_SYNC_TIMEOUT = 12.0

SlotState = Literal[
    "loaded", "empty", "unknown", "unavailable", "stale", "staged", "last_known"
]
SnapshotStatus = Literal["ready", "partial", "unavailable", "blocked"]


@dataclass(frozen=True)
class PrinterSlot:
    id: str
    position: int
    name: str
    state: SlotState = "unknown"
    verified_loaded: bool = False
    spool_id: int | None = None
    spool_scope_id: str | None = None
    observed_at: datetime | None = None
    material: str | None = None
    filament_name: str | None = None
    palette_values: dict | None = None
    color_source: str | None = None
    message: str | None = None


@dataclass(frozen=True)
class PrinterSnapshot:
    printer: dict
    status: SnapshotStatus
    message: str
    fetched_at: datetime
    slots: list[PrinterSlot]
    staged: list[dict] = field(default_factory=list)
    observed_at: datetime | None = None


def printer_summary(connection: PrinterConnection) -> dict:
    return {
        "id": connection.id,
        "name": connection.name,
        "provider": connection.provider,
    }


def _text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip()[:120] or None
    return None


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _tray_color(attributes: dict) -> str | None:
    colors = attributes.get("cols")
    if isinstance(colors, list) and len(colors) > 1:
        return None
    value = attributes.get("color")
    if not isinstance(value, str):
        return None
    rgb = value.removeprefix("#").upper()
    if re.fullmatch(r"[0-9A-F]{6}FF", rgb):
        rgb = rgb[:6]
    return "#" + rgb if re.fullmatch(r"[0-9A-F]{6}", rgb) else None


def _tray_slot(
    entity: str, position: int, payload: object, now: datetime
) -> PrinterSlot:
    slot = {"id": entity, "position": position, "name": f"Tray {position}"}
    if not isinstance(payload, dict) or payload.get("entity_id") != entity:
        return PrinterSlot(
            **slot, message="Home Assistant returned a different or invalid entity."
        )

    # An unchanged state can still be reported recently. Older Home Assistant
    # versions only expose last_updated through the REST API.
    timestamp = payload.get("last_reported", payload.get("last_updated"))
    observed_at = _timestamp(timestamp)
    if observed_at is not None and observed_at <= now + _CLOCK_TOLERANCE:
        slot["observed_at"] = observed_at
    state = _text(payload.get("state"))
    attributes = payload.get("attributes")
    if isinstance(attributes, dict):
        slot["name"] = _text(attributes.get("friendly_name")) or slot["name"]
    if state == "unavailable":
        return PrinterSlot(
            **slot, state="unavailable", message="Tray sensor is unavailable."
        )
    if not state or state == "unknown" or not isinstance(attributes, dict):
        return PrinterSlot(**slot, message="Tray state is unknown.")
    if "observed_at" not in slot:
        return PrinterSlot(
            **slot, message="Tray sensor has no usable report timestamp."
        )
    if now - observed_at > _TRAY_STALE_AFTER:
        return PrinterSlot(
            **slot, state="stale", message="Tray sensor has not reported in 15 minutes."
        )

    empty = attributes.get("empty")
    if empty is True:
        return PrinterSlot(**slot, state="empty")
    if empty is not False:
        return PrinterSlot(
            **slot, message="Tray sensor did not report whether the tray is empty."
        )

    color = _tray_color(attributes)
    return PrinterSlot(
        **slot,
        state="loaded",
        material=_text(attributes.get("type")),
        filament_name=_text(attributes.get("name")),
        palette_values={
            "hex": color,
            "lab": None,
            "lab_provenance": None,
            "td_mm": None,
        }
        if color
        else None,
        color_source="Home Assistant tray color (fallback)" if color else None,
        message="Spool identity and TD are unknown."
        if color
        else "Tray has no usable single color.",
    )


class ProviderReadError(Exception):
    def __init__(self, message: str, *, stop=False, status_code=None):
        super().__init__(message)
        self.stop = stop
        self.status_code = status_code


def read_provider_json(
    client: httpx.Client,
    path: str,
    deadline: float,
    *,
    limit: int,
    provider: str,
    resource: str,
    request_timeout: float,
) -> object:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ProviderReadError(f"{provider} sync timed out.", stop=True)
    try:
        with client.stream(
            "GET", path, timeout=min(request_timeout, remaining)
        ) as response:
            if response.status_code != 200:
                raise ProviderReadError(
                    f"{provider} returned HTTP {response.status_code}.",
                    stop=True,
                    status_code=response.status_code,
                )
            if (
                response.headers.get("content-encoding", "identity").lower()
                != "identity"
            ):
                raise ProviderReadError(
                    f"{provider} returned an unsupported content encoding."
                )
            body = bytearray()
            for chunk in response.iter_bytes():
                if monotonic() > deadline:
                    raise ProviderReadError(f"{provider} sync timed out.", stop=True)
                if len(body) + len(chunk) > limit:
                    raise ProviderReadError(
                        f"{provider} {resource} response is too large."
                    )
                body.extend(chunk)
            return json.loads(body)
    except (httpx.HTTPError, OSError):
        raise ProviderReadError(
            f"Could not reach {provider}. Check the server connection.", stop=True
        ) from None
    except (ValueError, RecursionError):
        raise ProviderReadError(
            f"{provider} returned invalid {resource} JSON."
        ) from None


def home_assistant_snapshot(
    connection: PrinterConnection, *, transport: httpx.BaseTransport | None = None
) -> PrinterSnapshot:
    slots = []
    stop_message = (
        None
        if connection.token
        else "Save a Home Assistant access token before syncing."
    )
    with httpx.Client(
        base_url=connection.url + "/api/",
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            **(
                {"Authorization": f"Bearer {connection.token}"}
                if connection.token
                else {}
            ),
        },
        transport=transport,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        deadline = monotonic() + _SYNC_TIMEOUT
        for position, entity in enumerate(connection.entities, 1):
            if not stop_message:
                try:
                    payload = read_provider_json(
                        client,
                        f"states/{entity}",
                        deadline,
                        limit=_MAX_TRAY_RESPONSE_BYTES,
                        provider="Home Assistant",
                        resource="tray",
                        request_timeout=3.0,
                    )
                    slots.append(
                        _tray_slot(entity, position, payload, datetime.now(UTC))
                    )
                    continue
                except ProviderReadError as exc:
                    message = str(exc)
                    if exc.status_code == 404:
                        message = "Home Assistant tray entity was not found."
                    elif exc.status_code in (401, 403):
                        stop_message = message = (
                            "Home Assistant denied access. Check the saved token."
                        )
                    elif exc.stop:
                        stop_message = message
            else:
                message = stop_message
            slots.append(
                PrinterSlot(
                    entity,
                    position,
                    f"Tray {position}",
                    state="unavailable",
                    message=message,
                )
            )

    if all(slot.state == "unavailable" for slot in slots):
        status = "unavailable"
        message = stop_message or "The configured Home Assistant trays are unavailable."
    elif any(slot.state != "empty" and slot.palette_values is None for slot in slots):
        status = "partial"
        message = "Some configured trays have no current color. Review the slot states."
    else:
        status = "ready"
        message = "Synced Home Assistant trays. Tray colors are fallback values with unknown TD."
    return PrinterSnapshot(
        printer_summary(connection), status, message, datetime.now(UTC), slots
    )
