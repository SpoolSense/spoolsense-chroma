"""Portable local optical measurements, independent of catalogue and capture device."""

import json
import sqlite3
from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictFloat,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)

from .colors import Lab, hex_to_lab, hex_to_srgb, srgb_to_hex, validate_lab

type Scope = Literal["spool", "batch", "filament"]
type SampleType = Literal["raw_filament", "printed_sample"]
type LabProvenance = Literal["measured", "derived"]
type Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)
]
type LabCoordinates = tuple[StrictFloat, StrictFloat, StrictFloat]


def validate_derived_lab(hex_color: str, lab: tuple[float, float, float]) -> None:
    """Allow a stored D65/2° conversion rounded to the nearest integer."""
    if any(abs(a - b) > 0.501 for a, b in zip(hex_to_lab(hex_color), lab, strict=True)):
        raise ValueError("Derived Lab must match the D65/2° conversion of hex")


class Measurement(BaseModel):
    """An observation attached to one namespaced spool, batch, or shared filament."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    id: UUID = Field(default_factory=uuid4)
    scope: Scope
    scope_id: Label
    hex: str
    lab: LabCoordinates | None = None
    lab_provenance: LabProvenance | None = None
    td_mm: Annotated[StrictFloat, Field(ge=0)] | None = None
    source: Label
    device: Label | None = None
    sample_type: SampleType
    measured_at: AwareDatetime
    sample_count: Annotated[int, Field(strict=True, ge=1)] | None = None
    stability: Literal["stable", "unstable", "unknown"] = "unknown"
    raw_data: JsonValue = None
    external_spool_id: Label | None = None
    external_filament_id: Label | None = None

    @field_validator("scope_id")
    @classmethod
    def namespaced_scope_id(cls, value: str) -> str:
        namespace, _, identity = value.partition(":")
        if not namespace.strip() or not identity.strip():
            raise ValueError("scope_id requires an inventory namespace and identity")
        return value

    @field_validator("hex")
    @classmethod
    def normalize_hex(cls, value: str) -> str:
        return srgb_to_hex(hex_to_srgb(value))

    @field_validator("measured_at", mode="before")
    @classmethod
    def timestamp_type(cls, value):
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "measured_at requires an ISO timestamp with a UTC offset"
            ) from exc

    @field_validator("measured_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("measured_at is outside the UTC datetime range") from exc

    @field_serializer("measured_at")
    def format_timestamp(self, value: datetime) -> str:
        # SQLite orders the UTC strings, including subsecond readings.
        return value.isoformat(timespec="microseconds")

    @field_validator("raw_data")
    @classmethod
    def bound_raw_data(cls, value):
        if (
            len(json.dumps(value, allow_nan=False, separators=(",", ":")).encode())
            > 65536
        ):
            raise ValueError("raw_data exceeds 64 KiB")
        return value

    @model_validator(mode="after")
    def validate_lab_provenance(self) -> Self:
        if (self.lab is None) != (self.lab_provenance is None):
            raise ValueError("Lab and lab_provenance must be supplied together")
        if self.lab is not None:
            validate_lab(Lab(*self.lab))
            if self.lab_provenance == "derived":
                validate_derived_lab(self.hex, self.lab)
        return self

    def palette_values(self) -> dict:
        return {
            "hex": self.hex,
            "lab": hex_to_lab(self.hex)
            if self.lab_provenance == "derived"
            else self.lab,
            "lab_provenance": self.lab_provenance,
            "td_mm": self.td_mm,
        }


class MeasurementBundle(BaseModel):
    """Versioned, additive exchange of observations. Imports require stable IDs."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    measurements: list[Measurement] = Field(strict=True)

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value

    @field_validator("measurements", mode="before")
    @classmethod
    def stable_ids(cls, values):
        if isinstance(values, list) and any(
            isinstance(item, dict) and "id" not in item for item in values
        ):
            raise ValueError("Every imported measurement requires a stable id")
        return values


class MeasurementStore:
    """Use the connection for the base ColorStore, regardless of catalogue source."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def import_bundle(self, bundle: MeasurementBundle) -> int:
        """Atomically insert new readings, ignoring identical replays."""
        inserted = 0
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            for record in bundle.measurements:
                payload = json.dumps(
                    record.model_dump(mode="json"), sort_keys=True, allow_nan=False
                )
                prior = self.connection.execute(
                    "SELECT payload FROM measurements WHERE id = ?", (str(record.id),)
                ).fetchone()
                if prior is None:
                    self.connection.execute(
                        "INSERT INTO measurements(payload) VALUES (?)", (payload,)
                    )
                    inserted += 1
                elif prior[0] != payload:
                    raise ValueError(f"Conflicting content for measurement {record.id}")
        return inserted

    def export_bundle(self) -> MeasurementBundle:
        rows = self.connection.execute(
            "SELECT payload FROM measurements ORDER BY measured_at, id"
        )
        return MeasurementBundle(
            schema_version=1,
            measurements=[Measurement.model_validate_json(row[0]) for row in rows],
        )

    def resolve(
        self,
        *,
        spool_id: str | None = None,
        batch_id: str | None = None,
        filament_id: str | None = None,
        sample_type: SampleType = "raw_filament",
    ) -> Measurement | None:
        """Pick the latest eligible reading within the most specific requested scope."""
        row = self.connection.execute(
            """SELECT payload FROM measurements WHERE stability != 'unstable'
               AND sample_type = ?
               AND ((scope = 'spool' AND scope_id = ?)
                 OR (scope = 'batch' AND scope_id = ?)
                 OR (scope = 'filament' AND scope_id = ?))
               ORDER BY CASE scope WHEN 'spool' THEN 1 WHEN 'batch' THEN 2 ELSE 3 END,
                        measured_at DESC, id DESC LIMIT 1""",
            (sample_type, spool_id, batch_id, filament_id),
        ).fetchone()
        return Measurement.model_validate_json(row[0]) if row else None
