"""Saved selection for the workbench's measurement device."""

import os
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class MeasurementDevice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = False
    source: Literal["td1s", "nix"] = "td1s"
    device_id: str = Field(default="", max_length=512)

    @model_validator(mode="after")
    def selected_device(self):
        if self.device_id and (
            not self.device_id.isprintable()
            or self.device_id != self.device_id.strip()
        ):
            raise ValueError("Select a valid measurement device")
        if self.enabled and not self.device_id:
            raise ValueError("Detect and select a device before enabling measurements")
        return self


def hardware_settings_router(db_path: Path, *, public: bool) -> APIRouter:
    router = APIRouter(prefix="/api/hardware")
    path = db_path.with_name(db_path.name + ".hardware-settings.json")
    lock = Lock()

    def private(response):
        response.headers["Cache-Control"] = "no-store"
        if public:
            raise HTTPException(403, "Hardware settings are disabled on public sites")

    @router.get("/settings")
    def read(response: Response):
        private(response)
        with lock:
            try:
                with path.open("rb") as stream:
                    data = stream.read(8193)
                if len(data) > 8192:
                    raise ValueError
                return MeasurementDevice.model_validate_json(data)
            except FileNotFoundError:
                return MeasurementDevice()
            except (OSError, ValueError):
                raise HTTPException(503, "Could not read hardware settings") from None

    @router.post("/settings")
    def save(body: MeasurementDevice, response: Response):
        private(response)
        temporary = None
        with lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(body.model_dump_json().encode())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
            except OSError:
                raise HTTPException(503, "Could not save hardware settings") from None
            finally:
                if temporary:
                    with suppress(OSError):
                        temporary.unlink(missing_ok=True)
        return body

    return router
