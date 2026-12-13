"""Private mappings from physical TD1S devices to printer slots."""

import os
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

_MAX_BYTES = 128 * 1024


class InlineBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: str = Field(min_length=1, max_length=512)
    connection_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    slot_id: str = Field(min_length=1, max_length=256)

    @field_validator("device_id", "slot_id")
    @classmethod
    def valid_identifier(cls, value):
        if not value.isprintable() or not value.strip() or value != value.strip():
            raise ValueError("Choose a valid device and physical printer slot.")
        return value


class InlineSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    mappings: tuple[InlineBinding, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def distinct_devices(self):
        if len({row.device_id for row in self.mappings}) != len(self.mappings):
            raise ValueError("Each inline TD1S must map to one printer slot.")
        return self

    def for_device(self, device_id) -> InlineBinding | None:
        return next((row for row in self.mappings if row.device_id == device_id), None)


class InlineSettingsError(RuntimeError):
    pass


class InlineSettingsStore:
    def __init__(self, db_path: Path):
        self.path = db_path.with_name(db_path.name + ".inline-settings.json")

    def load(self) -> InlineSettings:
        try:
            with self.path.open("rb") as stream:
                data = stream.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError
            return InlineSettings.model_validate_json(data)
        except FileNotFoundError:
            return InlineSettings(mappings=())
        except (ValueError, ValidationError, OSError):
            raise InlineSettingsError(
                "Could not read the saved inline device mappings."
            ) from None

    def save(self, settings: InlineSettings) -> None:
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = settings.model_dump_json().encode()
            if len(data) > _MAX_BYTES:
                raise InlineSettingsError(
                    "The inline device mappings exceed the storage limit."
                )
            with NamedTemporaryFile(
                dir=self.path.parent,
                prefix=self.path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise InlineSettingsError(
                "Could not save inline device mappings. Check the data directory."
            ) from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
