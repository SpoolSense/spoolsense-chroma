"""Publish a locally approved hardware reading to its original Spoolman spool."""

import hashlib
import hmac
import json
import re
import secrets
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .inventory import (
    InventoryConflict,
    InventoryError,
    InventoryNotFound,
    InventoryPatchRejected,
    InventoryUnavailable,
    SpoolmanClient,
)
from .measurements import Measurement
from .storage import ColorStore


class SaveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^[0-9a-f]{64}$", max_length=64)
    create_missing_fields: StrictBool = False


# Spoolman text fields require a JSON string, including the Lab triple.
_FIELDS = {
    "chroma_measurement_id": ("Chroma measurement ID", "text", None),
    "chroma_hex": ("Chroma RGB hex", "text", None),
    "chroma_td_mm": ("Chroma transmission distance", "float", "mm"),
    "chroma_lab": ("Chroma CIELAB coordinates (L*, a*, b*)", "text", None),
    "chroma_lab_provenance": ("Chroma Lab provenance", "text", None),
    "chroma_measured_at": ("Chroma measurement time (UTC)", "datetime", None),
    "chroma_source": ("Chroma measurement source", "text", None),
    "chroma_sample_count": ("Chroma sample count", "integer", None),
}
_LOCAL = "Approved locally."
_SAVED = "Verified the measurement on Spoolman."
_SCOPE = re.compile(r"(spoolman:[0-9a-f]{16}):spool:([1-9][0-9]{0,18})")


def _target(record: Measurement) -> tuple[str, int]:
    match = _SCOPE.fullmatch(record.scope_id)
    simulated = isinstance(record.raw_data, dict) and record.raw_data.get("simulated")
    if (
        record.scope != "spool"
        or record.source != "biqu-td1s"
        or record.stability != "stable"
        or record.sample_type != "raw_filament"
        or simulated
        or not match
        or record.external_spool_id != match[2]
        or not record.external_filament_id
    ):
        raise InventoryConflict(
            "Only an approved physical TD1S reading pinned to a Spoolman spool can be sent."
        )
    return match[1], int(match[2])


def _values(record: Measurement) -> dict:
    correction = (
        record.raw_data.get("device_calibration")
        if isinstance(record.raw_data, dict)
        else None
    )
    source = record.source
    if isinstance(correction, dict) and isinstance(correction.get("id"), str):
        source += ";chroma-calibration:" + correction["id"]
    return {
        "chroma_measurement_id": str(record.id),
        "chroma_hex": record.hex,
        "chroma_td_mm": record.td_mm,
        "chroma_lab": json.dumps(record.lab) if record.lab is not None else None,
        "chroma_lab_provenance": record.lab_provenance,
        "chroma_measured_at": record.measured_at.isoformat(timespec="microseconds"),
        "chroma_source": source,
        "chroma_sample_count": record.sample_count,
    }


def _missing_fields(client: SpoolmanClient) -> list[dict]:
    fields = {}
    for field in client.spool_fields():
        key = field.get("key")
        if (
            not isinstance(key, str)
            or field.get("entity_type") != "spool"
            or key in fields
        ):
            raise InventoryUnavailable(
                "Spoolman returned invalid spool field definitions."
            )
        fields[key] = field
    missing = []
    for key, (name, field_type, unit) in _FIELDS.items():
        expected = {"key": key, "name": name, "field_type": field_type, "unit": unit}
        if key not in fields:
            missing.append(expected)
        elif (fields[key].get("field_type"), fields[key].get("unit")) != (
            field_type,
            unit,
        ):
            raise InventoryConflict(
                f"Incompatible spool field {key}. Check its type and unit in Spoolman."
            )
    return missing


def _extras(client: SpoolmanClient, spool_id: int, record: Measurement) -> dict:
    spool = client.raw_spool(spool_id)
    filament = spool.get("filament")
    if (
        spool.get("archived", False) is not False
        or not isinstance(filament, dict)
        or type(filament.get("id")) is not int
        or str(filament["id"]) != record.external_filament_id
    ):
        raise InventoryConflict(
            "The spool is archived or its filament identity has changed."
        )
    extras = spool.get("extra")
    if not isinstance(extras, dict) or not all(
        isinstance(v, str) for v in extras.values()
    ):
        raise InventoryUnavailable("Spoolman returned an invalid or missing extra map.")
    return extras


def _current_values(extras: dict) -> dict:
    try:
        current = {key: json.loads(extras[key]) for key in _FIELDS if key in extras}
        # Spoolman fields can contain data from other clients. In particular,
        # Python accepts NaN/infinity even though the browser's JSON parser cannot.
        json.dumps(current, allow_nan=False)
        return current
    except (ValueError, RecursionError):
        raise InventoryConflict(
            "An existing Chroma value is invalid. Review the spool in Spoolman."
        ) from None


class MeasurementSync:
    """Access is serialized with the InventoryAccess lock, including connection changes."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._secret = secrets.token_bytes(32)

    def _store(self):
        if not self.db_path.is_file():
            raise InventoryNotFound("No local measurements have been approved.")
        store = ColorStore(self.db_path)
        store.connection.execute(
            """CREATE TABLE IF NOT EXISTS measurement_remote_status (
                   measurement_id TEXT PRIMARY KEY REFERENCES measurements(id),
                   status TEXT NOT NULL, message TEXT NOT NULL)"""
        )
        return store

    def _record(self, store, measurement_id):
        row = store.connection.execute(
            "SELECT payload FROM measurements WHERE id = ?", (str(measurement_id),)
        ).fetchone()
        if not row:
            raise InventoryNotFound("Approved measurement not found.")
        return Measurement.model_validate_json(row[0])

    def _outcome(self, store, record):
        row = store.connection.execute(
            "SELECT status, message FROM measurement_remote_status WHERE measurement_id = ?",
            (str(record.id),),
        ).fetchone()
        status, message = row if row else ("local", _LOCAL)
        return {
            "measurement_id": str(record.id),
            "scope_id": record.scope_id,
            "status": status,
            "message": message,
        }

    def _mark(self, store, record, status, message):
        with store.connection:
            store.connection.execute(
                """INSERT INTO measurement_remote_status VALUES (?, ?, ?)
                   ON CONFLICT(measurement_id) DO UPDATE SET status=excluded.status, message=excluded.message""",
                (str(record.id), status, message),
            )

    def status(self, measurement_id: UUID) -> dict:
        with self._store() as store:
            return self._outcome(store, self._record(store, measurement_id))

    def recent(self, limit, offset):
        if not self.db_path.exists():
            return {"measurements": [], "has_more": False}
        with self._store() as store:
            rows = store.connection.execute(
                """SELECT id AS measurement_id, scope_id, measured_at, json_extract(payload, '$.hex') AS hex,
                          CAST(json_extract(payload, '$.external_spool_id') AS INTEGER) AS spool_id,
                          COALESCE(status, 'local') AS status, COALESCE(message, ?) AS message
                   FROM measurements LEFT JOIN measurement_remote_status
                     ON measurement_remote_status.measurement_id=measurements.id
                   WHERE scope='spool' AND scope_id LIKE 'spoolman:%:spool:%'
                   AND stability='stable' AND sample_type='raw_filament'
                   AND json_extract(payload, '$.source')='biqu-td1s'
                   AND NOT COALESCE(json_extract(payload, '$.raw_data.simulated'), 0)
                   ORDER BY measured_at DESC, id DESC LIMIT ? OFFSET ?""",
                (_LOCAL, limit + 1, offset),
            ).fetchall()
            return {
                "measurements": [dict(row) for row in rows[:limit]],
                "has_more": len(rows) > limit,
            }

    def _preview(self, client, record):
        namespace, spool_id = _target(record)
        if client.namespace != namespace:
            raise InventoryConflict(
                "The selected Spoolman connection differs from the approved measurement."
            )
        extras = _extras(client, spool_id, record)
        missing = _missing_fields(client)
        values = _values(record)
        current = _current_values(extras)
        already_saved = not missing and current == {
            k: v for k, v in values.items() if v is not None
        }
        if current.get("chroma_measurement_id") == str(record.id) and not already_saved:
            raise InventoryConflict(
                "Spoolman has conflicting values for this measurement ID."
            )
        token_payload = json.dumps(
            [record.scope_id, values, extras, missing], sort_keys=True, allow_nan=False
        ).encode()
        return {
            "measurement_id": str(record.id),
            "scope_id": record.scope_id,
            "spool_id": spool_id,
            "token": hmac.digest(self._secret, token_payload, hashlib.sha256).hex(),
            "missing_fields": missing,
            "values": values,
            "current_values": current,
            "already_saved": already_saved,
        }, extras

    def run(self, client, measurement_id: UUID, approval: SaveInput | None = None):
        with self._store() as store:
            record = self._record(store, measurement_id)
            outcome = self._outcome(store, record)
            # A previous request could have reached the server before a disconnect.
            uncertain = outcome["status"] == "uncertain"
            try:
                preview, extras = self._preview(client, record)
                if preview["already_saved"]:
                    self._mark(store, record, "saved", _SAVED)
                elif outcome["status"] == "saved":
                    raise InventoryConflict(
                        "This previously verified measurement has been superseded or changed in Spoolman."
                    )
                if approval is None:
                    return preview
                if preview["already_saved"]:
                    return self._outcome(store, record)
                if not secrets.compare_digest(preview["token"], approval.token):
                    raise InventoryConflict(
                        "The spool or field definitions changed. Review again before saving."
                    )
                if preview["missing_fields"] and not approval.create_missing_fields:
                    raise InventoryConflict(
                        "Approve creation of the listed spool fields before saving."
                    )
                version = client.server_version()
                per_key = version >= (0, 22, 0)
                clearing = [key for key, value in preview["values"].items() if value is None and key in extras]
                if per_key and version < (0, 26, 0) and clearing:
                    raise InventoryConflict(
                        "Spoolman 0.22 through 0.25 cannot clear these existing typed fields. "
                        "Upgrade Spoolman to 0.26 or later before saving this reading; "
                        "the local measurement is kept."
                    )
                self._create_fields(client, preview["missing_fields"])
                spool_id = preview["spool_id"]
                # Field creation may take time. Recheck the entire read snapshot directly before PATCH.
                if _extras(client, spool_id, record) != extras:
                    raise InventoryConflict(
                        "Spool extras changed during review. Review again before saving."
                    )
                merged = {} if per_key else dict(extras)
                for key, value in preview["values"].items():
                    if value is not None:
                        merged[key] = json.dumps(value, allow_nan=False)
                    elif key in extras:
                        if per_key:
                            merged[key] = None
                        else:
                            merged.pop(key, None)
                uncertain = True
                self._mark(
                    store,
                    record,
                    "uncertain",
                    "Spoolman write started. Review again to verify its outcome.",
                )
                client.patch_spool_extras(spool_id, merged)
                verified = _extras(client, spool_id, record)
                expected = {k: v for k, v in merged.items() if v is not None}
                actual = {k: v for k, v in verified.items() if k in _FIELDS} if per_key else verified
                if actual != expected:
                    raise InventoryConflict(
                        "The Spoolman read-back differs from the submitted extras. Review the spool before retrying."
                    )
            except InventoryError as exc:
                # Keep confirmed history if another writer later replaces the measurement.
                if outcome["status"] != "saved":
                    status = (
                        "uncertain"
                        if uncertain and not isinstance(exc, InventoryPatchRejected)
                        else "failed"
                    )
                    self._mark(store, record, status, str(exc))
                raise
            self._mark(store, record, "saved", _SAVED)
            return self._outcome(store, record)

    @staticmethod
    def _create_fields(client, missing):
        if not missing:
            return
        created = []
        try:
            for field in missing:
                key = field["key"]
                # POST is an upsert. Skip a compatible field created since review.
                if key in {f["key"] for f in _missing_fields(client)}:
                    client.create_spool_field(
                        key,
                        {
                            k: v
                            for k, v in field.items()
                            if k != "key" and v is not None
                        },
                    )
                    created.append(key)
            if _missing_fields(client):
                raise InventoryConflict(
                    "Some approved field definitions are still missing."
                )
        except InventoryError as exc:
            progress = ", ".join(created) or "none confirmed"
            raise type(exc)(
                f"Field setup incomplete (created: {progress}). {exc} Review the definitions again."
            ) from exc
