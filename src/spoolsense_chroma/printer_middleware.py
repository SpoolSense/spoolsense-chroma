"""Decode the versioned SpoolSense middleware printer inventory contract."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Annotated, Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .inventory_api import InventoryAccess, SpoolmanNamespaceMismatch
from .printer_inventory import (
    PrinterSlot,
    PrinterSnapshot,
    ProviderReadError,
    _timestamp,
    printer_summary,
    read_provider_json,
)
from .printer_settings import PrinterConnection

MIDDLEWARE_BLOCKED = "Klipper inventory requires the read-only printer API from SpoolSense middleware #130."
_MAX_RESPONSE_BYTES = 128 * 1024
_OBSERVATION_AGE = timedelta(seconds=30)
_FUTURE_TOLERANCE = timedelta(seconds=60)
_MAX_SLOTS = 64
_REQUEST_TIMEOUT = 8.0

SpoolId = Annotated[int, Field(gt=0, le=2**53 - 1)]
Label = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]
Timestamp = Annotated[str, Field(max_length=40)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class MiddlewarePrinter(ContractModel):
    id: str = Field(pattern=r"^klipper:[0-9a-f]{16}$")
    name: Label
    type: Literal["klipper"]


class MiddlewareSlot(ContractModel):
    id: Label
    name: Label
    position: int = Field(ge=1, le=4096)
    kind: Literal["toolhead", "toolhead_stage", "afc_lane", "happy_hare_gate"]
    state: Literal["loaded", "empty", "last_known", "unavailable", "unknown"]
    verified_loaded: bool
    spool_id: SpoolId | None
    observed_at: Timestamp | None
    color_hex: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None
    material: Label | None

    @model_validator(mode="after")
    def validate_assignment(self):
        if self.verified_loaded and (
            self.state != "loaded" or self.spool_id is None or self.observed_at is None
        ):
            raise ValueError("Invalid verified loaded assignment.")
        if (
            self.state in ("empty", "unavailable", "unknown")
            and self.spool_id is not None
        ):
            raise ValueError("An unassigned slot cannot include a spool ID.")
        return self


class MiddlewareStaged(ContractModel):
    kind: Literal["afc_stage", "toolhead_stage", "happy_hare_stage"]
    spool_id: SpoolId | None


class MiddlewareSnapshot(ContractModel):
    schema_version: int = Field(ge=1, le=1)
    printer: MiddlewarePrinter
    status: Literal["ready", "partial", "unavailable"]
    observed_at: Timestamp
    spoolman_namespace: Annotated[str, Field(pattern=r"^spoolman:[0-9a-f]{16}$")] | None
    slots: list[MiddlewareSlot] = Field(max_length=_MAX_SLOTS)
    staged: list[MiddlewareStaged] = Field(max_length=2)

    @model_validator(mode="after")
    def validate_slots(self):
        positions = [slot.position for slot in self.slots]
        if sorted(set(positions)) != positions or len(
            {slot.id for slot in self.slots}
        ) != len(positions):
            raise ValueError(
                "Printer slot IDs and positions must be unique and physically ordered."
            )
        if self.status == "unavailable" and any(
            slot.verified_loaded for slot in self.slots
        ):
            raise ValueError("An unavailable printer cannot verify a loaded slot.")
        if not self.spoolman_namespace and any(
            slot.spool_id is not None for slot in self.slots
        ):
            raise ValueError("Printer spool assignments require a Spoolman namespace.")
        return self


def observation_is_fresh(observed_at: datetime | None, now: datetime) -> bool:
    return (
        observed_at is not None
        and -_FUTURE_TOLERANCE <= now - observed_at <= _OBSERVATION_AGE
    )


def _normalize_slots(
    snapshot: MiddlewareSnapshot,
    now: datetime,
    inventory: InventoryAccess,
    *,
    include_palette: bool,
) -> list[PrinterSlot]:
    namespace = snapshot.spoolman_namespace
    current = snapshot.status != "unavailable" and observation_is_fresh(
        _timestamp(snapshot.observed_at), now
    )
    deadline = monotonic() + _REQUEST_TIMEOUT
    catalogue = {}
    can_lookup = include_palette
    result = []
    for slot in snapshot.slots:
        observed_at = _timestamp(slot.observed_at)
        fresh = current and observation_is_fresh(observed_at, now)
        state = slot.state
        if not fresh and state in ("empty", "loaded"):
            state = "stale"
        scope = (
            f"{namespace}:spool:{slot.spool_id}"
            if namespace and slot.spool_id
            else None
        )
        verified = fresh and slot.verified_loaded and scope is not None
        spool = None
        message = None
        if include_palette and current and scope and (state == "last_known" or fresh):
            if (
                can_lookup
                and monotonic() <= deadline
                and slot.spool_id not in catalogue
            ):
                try:
                    catalogue[slot.spool_id] = inventory.get_spool(
                        slot.spool_id, expected_namespace=namespace
                    )
                except HTTPException as exc:
                    catalogue[slot.spool_id] = None
                    can_lookup = exc.status_code in (404, 409) and not isinstance(
                        exc, SpoolmanNamespaceMismatch
                    )
            spool = catalogue.get(slot.spool_id)
            if spool is None:
                verified = False
                scope = None
                message = (
                    "Assigned spool could not be resolved in the configured Spoolman."
                )
        elif include_palette:
            scope = None
        color = (
            slot.color_hex if current and state in ("loaded", "last_known") else None
        )
        values = spool.get("palette_values") if spool else None
        source = spool.get("color_source") if spool else None
        if not values and color:
            values = {"hex": color, "lab": None, "lab_provenance": None, "td_mm": None}
            source = "Middleware slot color (fallback)"
        result.append(
            PrinterSlot(
                id=slot.id,
                position=slot.position,
                name=slot.name,
                state=state,
                verified_loaded=verified,
                spool_id=slot.spool_id,
                spool_scope_id=scope,
                observed_at=observed_at,
                material=(spool or {}).get("material") or slot.material,
                filament_name=(spool or {}).get("name"),
                palette_values=values,
                color_source=source,
                message=message,
            )
        )
    return result


def middleware_snapshot(
    connection: PrinterConnection,
    inventory: InventoryAccess,
    *,
    include_palette: bool,
    transport: httpx.BaseTransport | None = None,
) -> PrinterSnapshot:
    printer = printer_summary(connection)
    try:
        with httpx.Client(
            base_url=connection.url + "/api/",
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            payload = read_provider_json(
                client,
                "printers",
                monotonic() + _REQUEST_TIMEOUT,
                limit=_MAX_RESPONSE_BYTES,
                provider="SpoolSense middleware",
                resource="printer inventory",
                request_timeout=_REQUEST_TIMEOUT,
            )
        snapshot = MiddlewareSnapshot.model_validate(payload)
    except ProviderReadError as exc:
        blocked = exc.status_code == 404
        return PrinterSnapshot(
            printer,
            "blocked" if blocked else "unavailable",
            MIDDLEWARE_BLOCKED if blocked else str(exc),
            datetime.now(UTC),
            [],
        )
    except ValidationError:
        return PrinterSnapshot(
            printer,
            "unavailable",
            "Middleware returned an invalid or unsupported printer inventory.",
            datetime.now(UTC),
            [],
        )

    printer["provider_printer_id"] = snapshot.printer.id
    printer["provider_name"] = snapshot.printer.name
    fingerprint = hashlib.sha256(
        f"{connection.url}\n{snapshot.printer.id}".encode()
    ).hexdigest()
    printer["printer_scope_id"] = "middleware:" + fingerprint[:24]
    now = datetime.now(UTC)
    slots = _normalize_slots(snapshot, now, inventory, include_palette=include_palette)
    observed_at = _timestamp(snapshot.observed_at)
    checked_at = datetime.now(UTC)
    envelope_fresh = observation_is_fresh(observed_at, checked_at)
    for index, slot in enumerate(slots):
        occupancy_expired = slot.state in ("loaded", "empty") and (
            not envelope_fresh or not observation_is_fresh(slot.observed_at, checked_at)
        )
        if occupancy_expired or not envelope_fresh:
            slots[index] = replace(
                slot,
                state="stale" if occupancy_expired else slot.state,
                verified_loaded=False,
                spool_scope_id=None,
                palette_values=None,
                color_source=None,
            )
    if snapshot.status == "unavailable":
        status = "unavailable"
        message = "Middleware could not verify current Moonraker state."
    elif not envelope_fresh:
        status = "partial"
        message = "Middleware printer inventory is stale. Sync again before use."
    elif snapshot.status == "partial" or any(
        slot.state in ("stale", "unknown", "unavailable", "last_known")
        or (slot.state == "loaded" and include_palette and slot.palette_values is None)
        for slot in slots
    ):
        status = "partial"
        message = "Some assignments are unknown, last known, or missing optical information. Review the slots."
    else:
        status = "ready"
        message = "Synced printer slots from SpoolSense middleware."
    staged = [candidate.model_dump() for candidate in snapshot.staged]
    return PrinterSnapshot(printer, status, message, now, slots, staged, observed_at)
