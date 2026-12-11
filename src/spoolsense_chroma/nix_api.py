"""Private USB capture and explicit storage of printed-surface measurements."""

import os
import secrets
import sqlite3
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .measurements import Measurement, MeasurementBundle, MeasurementStore
from .nix_transport import NixCaptureError, capture_mini3
from .nix_usb import NixDiscoveryUnavailable, nix_usb_status
from .storage import ColorStore


class NixCaptureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(pattern=r"^[a-f0-9]{24}$")
    label: str = Field(min_length=1, max_length=120)

    @field_validator("label")
    @classmethod
    def sample_label(cls, value):
        value = value.strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Enter a sample label without control characters")
        return value


def nix_router(*, public: bool, db_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/nix")
    lock = Lock()
    pending = {}
    retention_seconds = 600
    session_file = Path(
        os.environ.get("CHROMA_NIX_SESSION_FILE") or db_path.parent / "nix-session.bin"
    )

    def enabled(response):
        response.headers["Cache-Control"] = "no-store"
        if public:
            raise HTTPException(403, "Nix access is disabled on public sites")

    def initialization():
        try:
            with session_file.open("rb") as stream:
                packet = stream.read(22)
        except OSError:
            raise HTTPException(
                503,
                "Nix USB capture needs local session setup. See the Nix setup guide.",
            ) from None
        if len(packet) != 21 or packet[0] != 0xF0:
            raise HTTPException(503, "The local Nix session setup is invalid.")
        return packet

    def prune():
        for identifier, context in list(pending.items()):
            if monotonic() - context["created"] > retention_seconds:
                pending.pop(identifier)

    @router.get("/devices")
    def devices(response: Response):
        enabled(response)
        try:
            status = nix_usb_status()
        except NixDiscoveryUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        try:
            initialization()
            capability = {
                "available": True,
                "reason": "Experimental printed-surface capture",
            }
        except HTTPException as exc:
            capability = {"available": False, "reason": exc.detail}
        return {**status, "capture": capability}

    @router.post("/captures")
    def capture(body: NixCaptureInput, response: Response):
        enabled(response)
        packet = initialization()
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "A Nix operation is already running.")
        try:
            prune()
            if len(pending) >= 16:
                raise HTTPException(
                    409,
                    "Too many pending Nix captures. Discard a capture to continue. "
                    "Saved measurements will remain in the ledger.",
                )
            try:
                result = capture_mini3(packet, device_id=body.device_id)
            except NixCaptureError as exc:
                raise HTTPException(503, str(exc)) from None
            identifier = uuid4()
            try:
                color = result["colors"]["D65"]
                if (color["illuminant"], color["observer_degrees"], color["mode"]) != (
                    "D65",
                    2,
                    "M2",
                ):
                    raise ValueError("Unexpected color reference")
                record = Measurement(
                    id=identifier,
                    scope="batch",
                    scope_id=f"local-sample:{body.label}",
                    hex=color["hex"],
                    lab=tuple(color["lab"]),
                    lab_provenance="measured",
                    source="nix-mini3-usb-experimental",
                    device="Nix Mini 3",
                    sample_type="printed_sample",
                    measured_at=result["captured_at"],
                    sample_count=1,
                    stability="unknown",
                    raw_data={**result, "sample_label": body.label},
                )
            except (KeyError, TypeError, ValueError):
                raise HTTPException(
                    502, "Nix returned an invalid color measurement."
                ) from None
            token = secrets.token_urlsafe(32)
            pending[str(identifier)] = {
                "created": monotonic(),
                "token": token,
                "record": record,
                "saved": False,
            }
            return {
                "capture_id": str(identifier),
                "capture_token": token,
                "measurement": record.model_dump(mode="json"),
                "saved": False,
            }
        finally:
            lock.release()

    def context_for(identifier, token):
        prune()
        context = pending.get(identifier)
        if (
            not context
            or not token
            or not token.isascii()
            or not secrets.compare_digest(token, context["token"])
        ):
            raise HTTPException(404, "Nix capture not found or expired.")
        return context

    @router.post("/captures/{capture_id}/save")
    def save(
        capture_id: str,
        response: Response,
        x_chroma_nix_token: Annotated[str | None, Header()] = None,
    ):
        enabled(response)
        with lock:
            context = context_for(capture_id, x_chroma_nix_token)
            record = context["record"]
            if not context["saved"]:
                try:
                    db_path.parent.mkdir(parents=True, exist_ok=True)
                    with ColorStore(db_path) as store:
                        MeasurementStore(store.connection).import_bundle(
                            MeasurementBundle(schema_version=1, measurements=[record])
                        )
                except (OSError, sqlite3.Error, ValueError):
                    raise HTTPException(
                        503,
                        "Could not save the Nix reading. It is still available to retry.",
                    ) from None
                context["saved"] = True
            return {"measurement": record.model_dump(mode="json"), "saved": True}

    @router.post("/captures/{capture_id}/discard")
    def discard(
        capture_id: str,
        response: Response,
        x_chroma_nix_token: Annotated[str | None, Header()] = None,
    ):
        enabled(response)
        with lock:
            context_for(capture_id, x_chroma_nix_token)
            pending.pop(capture_id)
        return {"discarded": True}

    @router.get("/measurements")
    def measurements(response: Response):
        enabled(response)
        if not db_path.exists():
            return {"schema_version": 1, "measurements": []}
        try:
            with ColorStore(db_path) as store:
                rows = store.connection.execute(
                    """SELECT payload FROM measurements
                       WHERE sample_type = 'printed_sample'
                       AND json_extract(payload, '$.source') = 'nix-mini3-usb-experimental'
                       ORDER BY measured_at DESC, id DESC LIMIT 50"""
                ).fetchall()
                records = [Measurement.model_validate_json(row[0]) for row in rows]
        except (OSError, sqlite3.Error, ValueError):
            raise HTTPException(503, "Could not read saved Nix measurements.") from None
        return MeasurementBundle(schema_version=1, measurements=records).model_dump(
            mode="json"
        )

    return router
