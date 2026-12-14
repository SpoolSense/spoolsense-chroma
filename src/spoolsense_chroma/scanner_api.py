"""Private capture and explicit approval endpoints for a host-owned scanner."""

import secrets
import sqlite3
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from .calibration import ReferenceInput, reference_check
from .colors import hex_to_lab
from .device_calibration import (
    DeviceCalibrationInput,
    DeviceCalibrationStore,
    apply_profile,
    build_profile,
)
from .inline_settings import InlineSettings, InlineSettingsError, InlineSettingsStore
from .measurements import Measurement, MeasurementBundle, MeasurementStore
from .printer_api import InlineAssignmentChanged
from .scanner import ScannerBusy, ScannerNotFound, ScannerService, ScannerUnavailable
from .storage import ColorStore


class CaptureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=512)
    scope_id: str | None = Field(default=None, min_length=3, max_length=230)
    inventory_spool_id: int | None = Field(default=None, ge=1, strict=True)
    inventory_scope_id: str | None = Field(default=None, min_length=3, max_length=230)
    inline: StrictBool = False
    calibration_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    calibration_confirmed: StrictBool = False

    @model_validator(mode="after")
    def one_identity(self):
        if (
            sum(
                (
                    self.scope_id is not None,
                    self.inventory_spool_id is not None,
                    self.inline,
                )
            )
            != 1
        ):
            raise ValueError(
                "Choose one spool identity: local, inventory, or the inline TD1S slot"
            )
        if (self.inventory_scope_id is None) != (self.inventory_spool_id is None):
            raise ValueError("Inventory capture requires the selected spool scope")
        return self

    @field_validator("scope_id")
    @classmethod
    def scoped_identity(cls, value):
        if value is None:
            return None
        value = value.strip()
        if value.startswith("spoolman:"):
            raise ValueError(
                "Select an inventory spool to capture a Spoolman measurement"
            )
        namespace, _, identity = value.partition(":")
        if (
            not namespace.strip()
            or not identity.strip()
            or any(ord(c) < 32 for c in value)
        ):
            raise ValueError(
                "Supply a namespaced spool identity without control characters"
            )
        return value


def scanner_router(
    db_path: Path,
    *,
    public: bool,
    service: ScannerService | None,
    inventory=None,
    printers=None,
):
    router = APIRouter(prefix="/api/scanner")
    lock = Lock()
    captures = {}
    mapping_store = InlineSettingsStore(db_path)
    calibration_store = DeviceCalibrationStore(db_path.resolve())
    retention_seconds = 600
    max_captures = 16

    def enabled():
        if public:
            raise HTTPException(403, "Scanner access is disabled on public sites")
        if service is None:
            raise HTTPException(503, "Scanner service is unavailable")
        return service

    def call(method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except ScannerBusy as exc:
            raise HTTPException(409, str(exc)) from exc
        except ScannerNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ScannerUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except InlineSettingsError as exc:
            raise HTTPException(503, str(exc)) from exc
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(
                503, "Could not access device calibration storage"
            ) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def prune():
        now = monotonic()
        for capture_id, context in list(captures.items()):
            if now - context["created"] > retention_seconds:
                captures.pop(capture_id)

    def context_for(capture_id, token):
        prune()
        context = captures.get(capture_id)
        if (
            not context
            or not token
            or not token.isascii()
            or not secrets.compare_digest(context["owner"], token)
        ):
            raise HTTPException(404, "Capture not found or expired")
        return context

    def snapshot(capture_id, context):
        state = call(enabled().capture_status, capture_id, owner=context["owner"])
        state = {**state, "scope_id": context["scope_id"]}
        if context.get("inventory_spool"):
            state["inventory_spool"] = context["inventory_spool"]
        if context.get("inline_binding"):
            state["inline_binding"] = context["inline_binding"]
        if state.get("result"):
            if profile := context.get("calibration"):
                try:
                    state["result"] = apply_profile(state["result"], profile)
                except ValueError as exc:
                    state["result"] = {
                        **state["result"],
                        "stability": "unknown",
                        "raw_data": {
                            **state["result"]["raw_data"],
                            "calibration_error": str(exc),
                        },
                    }
                    state["message"] = str(exc)
            state["result"] = {
                **state["result"],
                "lab": hex_to_lab(state["result"]["hex"]),
                "lab_provenance": "derived",
            }
        return state

    @router.get("/calibrations")
    def calibrations():
        enabled()
        return call(calibration_store.list)

    def candidate(body):
        devices = call(enabled().discover)
        device = next((d for d in devices if d["id"] == body.device_id), None)
        if device is None:
            raise HTTPException(
                409, "Connect the profile's device before building a calibration"
            )
        return call(build_profile, body, simulated=device["simulated"])

    @router.post("/calibrations/preview")
    def preview_calibration(body: DeviceCalibrationInput):
        return candidate(body)

    @router.post("/calibrations")
    def save_calibration(body: DeviceCalibrationInput):
        profile = candidate(body)
        call(calibration_store.save, profile)
        return profile

    @router.get("/settings")
    def settings():
        enabled()
        return call(mapping_store.load)

    @router.post("/settings")
    def save_settings(body: InlineSettings):
        scanner = enabled()

        def current_settings():
            try:
                return mapping_store.load()
            except InlineSettingsError:
                return InlineSettings(mappings=())

        with lock:
            previous = current_settings()
        changed = [row for row in body.mappings if row not in previous.mappings]
        if changed:
            if printers is None:
                raise HTTPException(503, "Printer inventory is unavailable")
            devices = {device["id"] for device in call(scanner.discover)}
            snapshots = {}
            for row in changed:
                if row.device_id not in devices:
                    raise HTTPException(409, "The selected TD1S is not connected")
                if row.connection_id not in snapshots:
                    snapshots[row.connection_id] = printers.snapshot(row.connection_id)
                printer = snapshots[row.connection_id]
                if printer.status in ("unavailable", "blocked"):
                    raise HTTPException(409, printer.message)
                if not any(slot.id == row.slot_id for slot in printer.slots):
                    raise HTTPException(409, "The selected physical slot was not reported by this printer")
        with lock:
            if current_settings() != previous:
                raise HTTPException(409, "Device mappings changed. Review them and save again.")
            call(mapping_store.save, body)
            for context in captures.values():
                binding = context.get("mapping")
                if binding is not None and binding not in body.mappings:
                    context["identity_changed"] = True
            return body

    def inline_spool(binding):
        if printers is None:
            raise HTTPException(503, "Printer inventory is unavailable")
        return printers.verified_spool(binding.connection_id, binding.slot_id)

    @router.get("")
    def discover():
        scanner = enabled()
        try:
            devices = scanner.discover()
        except ScannerUnavailable as exc:
            return {
                "available": False,
                "simulated": False,
                "devices": [],
                "message": str(exc),
            }
        return {
            "available": True,
            "simulated": any(d["simulated"] for d in devices),
            "devices": devices,
            "message": "Select a device to capture fresh readings."
            if devices
            else "No TD1S found. Connect it by USB and refresh devices. Manual colors still work.",
        }

    @router.post("/captures", status_code=202)
    def start(body: CaptureInput):
        scanner = enabled()
        owner = secrets.token_urlsafe(32)
        spool = None
        scope_id = body.scope_id
        if body.inventory_spool_id is not None:
            if inventory is None:
                raise HTTPException(503, "Spoolman is not configured")
            # Refresh identity before opening hardware; no remote write is performed.
            spool = inventory.get_spool(body.inventory_spool_id)
            scope_id = spool["spool_scope_id"]
            if scope_id != body.inventory_scope_id:
                raise HTTPException(
                    409, "Inventory changed. Select the spool again before measuring."
                )
        binding = None
        if body.inline:
            with lock:
                binding = call(mapping_store.load).for_device(body.device_id)
            if binding is None:
                raise HTTPException(409, "Map this TD1S to a printer slot before an inline capture.")
            spool = inline_spool(binding)
            scope_id = spool["spool_scope_id"]
        with lock:
            calibration = None
            if body.calibration_id is not None:
                if not body.calibration_confirmed:
                    raise HTTPException(
                        409, "Confirm the device setup before using its calibration"
                    )
                calibration = call(calibration_store.get, body.calibration_id)
                if (
                    calibration is None
                    or calibration["input"]["device_id"] != body.device_id
                ):
                    raise HTTPException(
                        409, "Choose a saved calibration for this device"
                    )
            inline_binding = None
            if body.inline:
                if call(mapping_store.load).for_device(body.device_id) != binding:
                    raise HTTPException(409, "Device mappings changed. Start the capture again.")
                inline_binding = {
                    **binding.model_dump(),
                    "printer_name": spool["printer_name"],
                    "slot_name": spool["slot_name"],
                    "printer_scope_id": spool["printer_scope_id"],
                }
            prune()
            state = call(scanner.start_capture, body.device_id, owner=owner)
            scope_id = ("simulated:" if state["simulated"] else "") + scope_id
            captures[state["id"]] = {
                "owner": owner,
                "scope_id": scope_id,
                "created": monotonic(),
                "mapping": binding,
                "inline_binding": inline_binding,
                "spool_scope_id": spool["spool_scope_id"] if spool else None,
                "inventory_spool": spool,
                "calibration": calibration,
            }
            while len(captures) > max_captures:
                captures.pop(next(iter(captures)))
            return {**snapshot(state["id"], captures[state["id"]]), "token": owner}

    @router.get("/captures/{capture_id}")
    def status(
        capture_id: str, x_chroma_scanner_token: Annotated[str | None, Header()] = None
    ):
        enabled()
        with lock:
            return snapshot(capture_id, context_for(capture_id, x_chroma_scanner_token))

    @router.post("/captures/{capture_id}/cancel")
    def cancel(
        capture_id: str, x_chroma_scanner_token: Annotated[str | None, Header()] = None
    ):
        scanner = enabled()
        with lock:
            context = context_for(capture_id, x_chroma_scanner_token)
            call(scanner.cancel, capture_id, owner=context["owner"])
            return snapshot(capture_id, context)

    @router.post("/captures/{capture_id}/reference-check")
    def check_reference(
        capture_id: str,
        body: ReferenceInput,
        x_chroma_scanner_token: Annotated[str | None, Header()] = None,
    ):
        enabled()
        with lock:
            context = context_for(capture_id, x_chroma_scanner_token)
            state = snapshot(capture_id, context)
            if state["state"] != "complete" or not state.get("result"):
                raise HTTPException(
                    409, "Complete a fresh capture before checking a reference"
                )
            # Reference checks always use the device output, never a host correction.
            raw_result = call(
                enabled().capture_status, capture_id, owner=context["owner"]
            )["result"]
            report = call(reference_check, raw_result, **body.model_dump())
            return {**report, "capture_id": capture_id, "scope_id": context["scope_id"]}

    @router.post("/captures/{capture_id}/save")
    def save(
        capture_id: str, x_chroma_scanner_token: Annotated[str | None, Header()] = None
    ):
        enabled()
        with lock:
            context = context_for(capture_id, x_chroma_scanner_token)
            if "approved" in context:
                return context["approved"]
            binding = context.get("mapping")
        spool = None
        if binding:
            try:
                spool = inline_spool(binding)
            except InlineAssignmentChanged:
                with lock:
                    context["identity_changed"] = True
                raise
        with lock:
            context = context_for(capture_id, x_chroma_scanner_token)
            if "approved" in context:
                return context["approved"]
            state = snapshot(capture_id, context)
            result = state.get("result")
            if result and result.get("raw_data", {}).get("calibration_error"):
                raise HTTPException(409, result["raw_data"]["calibration_error"])
            if (
                state["state"] != "complete"
                or not result
                or result["stability"] != "stable"
            ):
                raise HTTPException(409, "Capture a stable fresh reading before saving")
            if binding := context.get("mapping"):
                current_mapping = call(mapping_store.load).for_device(binding.device_id)
                if context.get("identity_changed") or current_mapping != binding:
                    context["identity_changed"] = True
                    raise HTTPException(
                        409,
                        "The inline device mapping or assignment changed. Review the reading and capture again.",
                    )
                if (
                    spool["spool_scope_id"] != context["spool_scope_id"]
                    or spool["filament_id"] != context["inventory_spool"]["filament_id"]
                    or spool["printer_scope_id"]
                    != context["inline_binding"]["printer_scope_id"]
                ):
                    context["identity_changed"] = True
                    raise HTTPException(
                        409,
                        "The inline printer or loaded spool changed. Review the reading and capture again.",
                    )
                result = {
                    **result,
                    "raw_data": {
                        **(result.get("raw_data") or {}),
                        "inline_binding": context["inline_binding"],
                    },
                }
            # Identity was fixed at capture start; save cannot silently retarget a spool.
            record = Measurement.model_validate(
                {
                    **result,
                    "id": capture_id,
                    "scope": "spool",
                    "scope_id": context["scope_id"],
                    "external_spool_id": str(context["inventory_spool"]["spool_id"])
                    if context.get("inventory_spool")
                    else None,
                    "external_filament_id": str(
                        context["inventory_spool"]["filament_id"]
                    )
                    if context.get("inventory_spool")
                    else None,
                }
            )
            db_path.parent.mkdir(parents=True, exist_ok=True)
            with ColorStore(db_path) as store:
                MeasurementStore(store.connection).import_bundle(
                    MeasurementBundle(schema_version=1, measurements=[record])
                )
            context["approved"] = {
                "measurement": record.model_dump(mode="json"),
                "palette_values": record.palette_values(),
            }
            return context["approved"]

    return router
