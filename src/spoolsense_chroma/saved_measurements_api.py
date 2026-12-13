"""Read approved local spool measurements without opening the scanner."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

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


def _read_page(
    db_path: Path, query: str, limit: int, offset: int
) -> tuple[list[Measurement], int]:
    if not db_path.exists():
        return [], 0
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        connection.execute("BEGIN")
        if not connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'measurements'"
        ).fetchone():
            return [], 0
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
    return [Measurement.model_validate_json(row[0]) for row in rows], total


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
            records, total = _read_page(db_path, q, limit, offset)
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
                }
                for record in records
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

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
            return {"deleted": deleted}
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "Saved filament could not be removed") from exc

    return router
