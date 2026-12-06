"""Private capture and explicit approval endpoints for a host-owned scanner."""

import secrets
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .colors import hex_to_lab
from .measurements import Measurement, MeasurementBundle, MeasurementStore
from .scanner import ScannerBusy, ScannerNotFound, ScannerService, ScannerUnavailable
from .storage import ColorStore


class CaptureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=512)
    scope_id: str = Field(min_length=3, max_length=230)

    @field_validator("scope_id")
    @classmethod
    def scoped_identity(cls, value):
        value = value.strip()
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


def scanner_router(db_path: Path, *, public: bool, service: ScannerService | None):
    router = APIRouter(prefix="/api/scanner")
    lock = Lock()
    captures = {}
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
        if state.get("result"):
            state["result"] = {
                **state["result"],
                "lab": hex_to_lab(state["result"]["hex"]),
                "lab_provenance": "derived",
            }
        return state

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
        with lock:
            prune()
            state = call(scanner.start_capture, body.device_id, owner=owner)
            scope_id = ("simulated:" if state["simulated"] else "") + body.scope_id
            captures[state["id"]] = {
                "owner": owner,
                "scope_id": scope_id,
                "created": monotonic(),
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

    @router.post("/captures/{capture_id}/save")
    def save(
        capture_id: str, x_chroma_scanner_token: Annotated[str | None, Header()] = None
    ):
        enabled()
        with lock:
            context = context_for(capture_id, x_chroma_scanner_token)
            state = snapshot(capture_id, context)
            result = state.get("result")
            if (
                state["state"] != "complete"
                or not result
                or result["stability"] != "stable"
            ):
                raise HTTPException(409, "Capture a stable fresh reading before saving")
            # Identity was fixed at capture start; save cannot silently retarget a spool.
            record = Measurement.model_validate(
                {
                    **result,
                    "id": capture_id,
                    "scope": "spool",
                    "scope_id": context["scope_id"],
                }
            )
            db_path.parent.mkdir(parents=True, exist_ok=True)
            with ColorStore(db_path) as store:
                MeasurementStore(store.connection).import_bundle(
                    MeasurementBundle(schema_version=1, measurements=[record])
                )
            return {
                "measurement": record.model_dump(mode="json"),
                "palette_values": record.palette_values(),
            }

    return router
