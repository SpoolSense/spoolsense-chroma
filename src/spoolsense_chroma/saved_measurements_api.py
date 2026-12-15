"""Read approved local spool measurements without opening the scanner."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .measurements import Measurement

_LOCAL_READINGS = """
    FROM measurements
    WHERE scope = 'spool'
      AND scope_id GLOB 'local:*'
      AND ((sample_type = 'raw_filament' AND stability = 'stable')
        OR (sample_type = 'printed_sample'
          AND stability != 'unstable'
          AND json_extract(payload, '$.source') = 'nix-mini3-usb-experimental'))
      AND casefold(json_extract(payload, '$.source')) != 'simulated-td1s'
      AND COALESCE(json_type(payload, '$.raw_data.simulated'), 'null') IN ('null', 'false')
      AND instr(casefold(substr(scope_id, 7)), ?) > 0
"""


class LocalFilamentDetails(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    material: str = Field(min_length=1, max_length=60)
    manufacturer: str = Field(default="", max_length=120)


def _read_page(
    db_path: Path, query: str, limit: int, offset: int
) -> tuple[list[Measurement], int, dict[str, dict[str, str]]]:
    if not db_path.exists():
        return [], 0, {}
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        connection.execute("BEGIN")
        if not connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'measurements'"
        ).fetchone():
            return [], 0, {}
        params = (query.casefold(),)
        total = connection.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT scope_id, sample_type "
            + _LOCAL_READINGS + ")", params
        ).fetchone()[0]
        rows = connection.execute(
            """
            SELECT payload FROM (
                SELECT payload, measured_at, id, ROW_NUMBER() OVER (
                    PARTITION BY scope_id, sample_type ORDER BY measured_at DESC, id DESC
                ) AS position
            """
            + _LOCAL_READINGS
            + """
            ) WHERE position = 1
            ORDER BY measured_at DESC, id DESC LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        ).fetchall()
        records = [Measurement.model_validate_json(row[0]) for row in rows]
        details = {}
        if records and connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'local_filament_details'"
        ).fetchone():
            scopes = list({record.scope_id for record in records})
            placeholders = ",".join("?" for _ in scopes)
            details = {
                scope_id: {"material": material, "manufacturer": manufacturer}
                for scope_id, material, manufacturer in connection.execute(
                    "SELECT scope_id, material, manufacturer FROM local_filament_details "
                    f"WHERE scope_id IN ({placeholders})", scopes,
                )
            }
    return records, total, details


def saved_measurements_router(db_path: Path, *, public: bool) -> APIRouter:
    router = APIRouter()

    @router.get("/api/saved-measurements")
    def saved_measurements(
        q: Annotated[str, Query(max_length=256)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ):
        if public:
            raise HTTPException(403, "Saved measurements are disabled on public sites")
        try:
            records, total, details = _read_page(db_path, q, limit, offset)
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise HTTPException(503, "Saved measurements are unavailable") from exc
        return {
            "entries": [
                {
                    "id": str(record.id),
                    "scope_id": record.scope_id,
                    "label": record.scope_id.removeprefix("local:"),
                    "measured_at": record.format_timestamp(record.measured_at),
                    "source": record.source,
                    "sample_type": record.sample_type,
                    "td1s_device_values": (
                        record.source == "biqu-td1s"
                        and record.td_mm is not None
                        and not (
                            isinstance(record.raw_data, dict)
                            and "device_calibration" in record.raw_data
                        )
                    ),
                    "sample_count": record.sample_count,
                    "palette_values": record.palette_values(),
                    **({"details": details[record.scope_id]} if record.scope_id in details else {}),
                }
                for record in records
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @router.patch("/api/saved-measurements/{measurement_id}/details")
    def update_details(
        measurement_id: UUID, details: LocalFilamentDetails, overwrite: bool = True
    ):
        if public:
            raise HTTPException(403, "Saved measurements are disabled on public sites")
        if not db_path.exists():
            raise HTTPException(404, "Saved filament not found")
        try:
            uri = db_path.resolve().as_uri() + "?mode=rw"
            with closing(sqlite3.connect(uri, uri=True)) as connection:
                connection.create_function("casefold", 1, str.casefold, deterministic=True)
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    if not connection.execute(
                        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'measurements'"
                    ).fetchone():
                        raise HTTPException(404, "Saved filament not found")
                    record = connection.execute(
                        "SELECT scope_id " + _LOCAL_READINGS + " AND id = ?",
                        ("", str(measurement_id)),
                    ).fetchone()
                    if record is None:
                        raise HTTPException(404, "Saved filament not found")
                    # Descriptive details belong to the spool, not its immutable readings.
                    connection.execute(
                        "CREATE TABLE IF NOT EXISTS local_filament_details ("
                        "scope_id TEXT PRIMARY KEY, material TEXT NOT NULL, manufacturer TEXT NOT NULL)"
                    )
                    conflict = (
                        "DO UPDATE SET material = excluded.material, manufacturer = excluded.manufacturer"
                        if overwrite else "DO NOTHING"
                    )
                    connection.execute(
                        "INSERT INTO local_filament_details (scope_id, material, manufacturer) "
                        f"VALUES (?, ?, ?) ON CONFLICT(scope_id) {conflict}",
                        (record[0], details.material, details.manufacturer),
                    )
                    saved = connection.execute(
                        "SELECT material, manufacturer FROM local_filament_details WHERE scope_id = ?",
                        (record[0],),
                    ).fetchone()
            return {"material": saved[0], "manufacturer": saved[1]}
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "Filament details could not be saved") from exc

    @router.delete("/api/saved-measurements/{measurement_id}")
    def remove_saved_filament(measurement_id: UUID):
        if public:
            raise HTTPException(403, "Saved measurements are disabled on public sites")
        if not db_path.exists():
            raise HTTPException(404, "Saved filament not found")
        try:
            uri = db_path.resolve().as_uri() + "?mode=rw"
            with closing(sqlite3.connect(uri, uri=True)) as connection:
                connection.create_function("casefold", 1, str.casefold, deterministic=True)
                connection.execute("PRAGMA foreign_keys = ON")
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    record = connection.execute(
                        "SELECT scope_id, sample_type " + _LOCAL_READINGS + " AND id = ?",
                        ("", str(measurement_id)),
                    ).fetchone()
                    if record is None:
                        raise HTTPException(404, "Saved filament not found")
                    matching = _LOCAL_READINGS + " AND scope_id = ? AND sample_type = ?"
                    params = ("", *record)
                    latest = connection.execute(
                        "SELECT id " + matching + " ORDER BY measured_at DESC, id DESC LIMIT 1",
                        params,
                    ).fetchone()[0]
                    if latest != str(measurement_id):
                        raise HTTPException(409, "A newer reading was saved. Refresh Local filaments before removing it.")
                    if connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                        "AND name = 'measurement_remote_status'"
                    ).fetchone():
                        connection.execute(
                            "DELETE FROM measurement_remote_status WHERE measurement_id IN "
                            "(SELECT id " + matching + ")",
                            params,
                        )
                    # Remove the eligible history together so an older reading does not reappear.
                    deleted = connection.execute(
                        "DELETE FROM measurements WHERE id IN (SELECT id " + matching + ")",
                        params,
                    ).rowcount
                    if connection.execute(
                        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'local_filament_details'"
                    ).fetchone() and not connection.execute(
                        "SELECT 1 " + _LOCAL_READINGS + " AND scope_id = ? LIMIT 1",
                        ("", record[0]),
                    ).fetchone():
                        connection.execute(
                            "DELETE FROM local_filament_details WHERE scope_id = ?", (record[0],)
                        )
            return {"deleted": deleted}
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "Saved filament could not be removed") from exc

    return router
