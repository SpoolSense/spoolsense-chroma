"""Local filament catalogue with sync data isolated from user measurements."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from .catalogue_search import search_rank
from .colors import Lab, hex_to_srgb, srgb_to_hex, validate_lab


@dataclass(frozen=True)
class FilamentColor:
    manufacturer: str
    name: str
    filament_type: str
    lab: Lab | None
    hex_color: str

    def __post_init__(self) -> None:
        if not all(
            isinstance(value, str) and value.strip()
            for value in (self.manufacturer, self.name, self.filament_type)
        ):
            raise ValueError("Manufacturer, name and filament type must be nonempty")
        if self.lab is not None:
            validate_lab(self.lab)
        hex_to_srgb(self.hex_color)


@dataclass(frozen=True)
class CatalogueEntry:
    id: str
    source_id: str | None
    origin: str
    color: FilamentColor
    last_synced: str | None
    transmission_distance: float | None
    parent_type: str | None = None


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS synced_swatches (
    source_id TEXT PRIMARY KEY NOT NULL CHECK (length(source_id) > 0),
    manufacturer TEXT NOT NULL,
    name TEXT NOT NULL,
    filament_type TEXT NOT NULL,
    l REAL CHECK (l BETWEEN 0 AND 100),
    a REAL,
    b REAL,
    hex_color TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    last_synced TEXT NOT NULL,
    CHECK ((l IS NULL AND a IS NULL AND b IS NULL) OR
           (l IS NOT NULL AND a IS NOT NULL AND b IS NOT NULL))
)""",
    """CREATE TABLE IF NOT EXISTS manual_swatches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT UNIQUE REFERENCES synced_swatches(source_id),
    manufacturer TEXT NOT NULL,
    name TEXT NOT NULL,
    filament_type TEXT NOT NULL,
    l REAL CHECK (l BETWEEN 0 AND 100),
    a REAL,
    b REAL,
    hex_color TEXT NOT NULL,
    transmission_distance REAL CHECK (transmission_distance >= 0),
    CHECK ((l IS NULL AND a IS NULL AND b IS NULL) OR
           (l IS NOT NULL AND a IS NOT NULL AND b IS NOT NULL))
)""",
    """CREATE TABLE IF NOT EXISTS catalogue_sync (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_attempt TEXT, last_success TEXT, error TEXT,
    owner TEXT, lease_until TEXT
)""",
    """INSERT OR IGNORE INTO catalogue_sync(id) VALUES (1)""",
)

_SOURCE = """
    SELECT 'source:' || s.source_id AS id, s.source_id, 'synced' AS origin,
           s.manufacturer, s.name, s.filament_type, s.l, s.a, s.b,
           s.hex_color, s.last_synced, s.transmission_distance, s.parent_type
    FROM synced_swatches s WHERE s.active = 1
"""
_EFFECTIVE = (
    _SOURCE
    + """
    AND NOT EXISTS (SELECT 1 FROM manual_swatches m WHERE m.source_id = s.source_id)
    UNION ALL
    SELECT CASE WHEN m.source_id IS NULL THEN 'manual:' || m.id
                ELSE 'source:' || m.source_id END,
           m.source_id, 'manual', m.manufacturer,
           m.name, m.filament_type, m.l, m.a, m.b, m.hex_color, s.last_synced,
           m.transmission_distance, NULL AS parent_type
    FROM manual_swatches m LEFT JOIN synced_swatches s ON s.source_id = m.source_id
"""
)
_SYNC_COLUMNS = (
    "source_id, manufacturer, name, filament_type, l, a, b, hex_color, "
    "raw_json, last_synced, parent_type, transmission_distance"
)
_SYNC_UPDATE = """
    ON CONFLICT(source_id) DO UPDATE SET
        manufacturer=excluded.manufacturer, name=excluded.name,
        filament_type=excluded.filament_type, l=excluded.l,
        a=excluded.a, b=excluded.b, hex_color=excluded.hex_color,
        raw_json=excluded.raw_json, last_synced=excluded.last_synced,
        parent_type=excluded.parent_type, transmission_distance=excluded.transmission_distance,
        active=1
"""


class ColorStore:
    """SQLite catalogue. Manual overrides replace the entire normalized record.

    Sync upserts never change manual records. Removing an override reveals the
    latest synced measurement again. Use as a context manager to close the DB.
    """

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.create_function("casefold", 1, str.casefold, deterministic=True)
        self.connection.create_function("search_rank", 6, search_rank, deterministic=True)
        try:
            self._migrate()
        except BaseException:
            self.close()
            raise

    def _migrate(self) -> None:
        if self.connection.execute("PRAGMA user_version").fetchone()[0] >= 2:
            return
        # Recheck under the writer lock when two processes open a legacy database.
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._migrate_catalogue()
            if version < 2:
                self.connection.execute(
                    """CREATE TABLE measurements (
                        payload TEXT NOT NULL CHECK (json_valid(payload)),
                        id TEXT AS (json_extract(payload, '$.id')) UNIQUE NOT NULL,
                        scope TEXT AS (json_extract(payload, '$.scope')) NOT NULL,
                        scope_id TEXT AS (json_extract(payload, '$.scope_id')) NOT NULL,
                        sample_type TEXT AS (json_extract(payload, '$.sample_type')) NOT NULL,
                        measured_at TEXT AS (json_extract(payload, '$.measured_at')) NOT NULL,
                        stability TEXT AS (json_extract(payload, '$.stability')) NOT NULL
                    )"""
                )
                self.connection.execute(
                    """CREATE INDEX measurements_by_scope ON measurements
                       (scope, scope_id, sample_type, measured_at DESC, id DESC)
                       WHERE stability != 'unstable'"""
                )
                self.connection.execute("PRAGMA user_version = 2")

    def _migrate_catalogue(self) -> None:
        for statement in _SCHEMA:
            self.connection.execute(statement)
        for column in (
            "active INTEGER NOT NULL DEFAULT 1",
            "parent_type TEXT",
            "transmission_distance REAL",
        ):
            self.connection.execute(f"ALTER TABLE synced_swatches ADD COLUMN {column}")
        self.connection.execute(
            """UPDATE synced_swatches SET
               parent_type = json_extract(raw_json, '$.filament_type.parent_type.name'),
               transmission_distance = CASE WHEN json_type(raw_json, '$.td')
                 IN ('integer','real') THEN json_extract(raw_json, '$.td') END"""
        )
        self.connection.execute("DROP VIEW IF EXISTS filament_colors")
        self.connection.execute("CREATE VIEW filament_colors AS " + _EFFECTIVE)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    @staticmethod
    def _values(color: FilamentColor) -> tuple:
        return (
            color.manufacturer,
            color.name,
            color.filament_type,
            *(color.lab if color.lab is not None else (None, None, None)),
            srgb_to_hex(hex_to_srgb(color.hex_color)),
        )

    def upsert_synced(
        self, source_id: str, color: FilamentColor, raw: dict[str, Any]
    ) -> None:
        """Record a successfully fetched swatch and its original API payload."""
        with self.connection:
            self.connection.execute(
                f"INSERT INTO synced_swatches ({_SYNC_COLUMNS}) "
                f"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) {_SYNC_UPDATE}",
                self._synced_values(
                    source_id, color, raw, datetime.now(UTC).isoformat()
                ),
            )

    def _synced_values(
        self, source_id: str, color: FilamentColor, raw: dict, timestamp: str
    ) -> tuple:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("Source ID must be a nonempty string")
        payload = json.dumps(raw, allow_nan=False, ensure_ascii=False)
        product_type = raw.get("filament_type") or {}
        parent = (
            product_type.get("parent_type") if isinstance(product_type, dict) else None
        )
        family = parent.get("name") if isinstance(parent, dict) else None
        distance = raw.get("td", raw.get("transmission_distance"))
        return (
            source_id,
            *self._values(color),
            payload,
            timestamp,
            family if isinstance(family, str) else None,
            distance if type(distance) in (int, float) and distance >= 0 else None,
        )

    def stage_swatches(
        self, records: Iterable[tuple[str, FilamentColor, dict]], timestamp: str
    ) -> None:
        """Stage one page in a connection-private temporary table."""
        with self.connection:
            self.connection.execute(
                f"CREATE TEMP TABLE IF NOT EXISTS pending_swatches AS "
                f"SELECT {_SYNC_COLUMNS} FROM synced_swatches WHERE 0"
            )
            self.connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS temp.pending_ids ON pending_swatches(source_id)"
            )
            self.connection.executemany(
                "INSERT INTO pending_swatches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self._synced_values(key, color, raw, timestamp)
                    for key, color, raw in records
                ),
            )

    def publish_staged(self) -> None:
        """Called inside the transaction that records a successful complete sync."""
        self.connection.execute("UPDATE synced_swatches SET active = 0")
        self.connection.execute(
            f"INSERT INTO synced_swatches ({_SYNC_COLUMNS}) "
            f"SELECT {_SYNC_COLUMNS} FROM pending_swatches WHERE 1 {_SYNC_UPDATE}"
        )
        # Retain source identities referenced by local overrides.
        self.connection.execute(
            """DELETE FROM synced_swatches WHERE active = 0 AND source_id NOT IN
               (SELECT source_id FROM manual_swatches WHERE source_id IS NOT NULL)"""
        )

    def save_manual(
        self,
        color: FilamentColor,
        *,
        source_id: str | None = None,
        transmission_distance: float | None = None,
    ) -> int:
        """Add a manual color or replace the override for an existing source ID."""
        if transmission_distance is not None and (
            not math.isfinite(transmission_distance) or transmission_distance < 0
        ):
            raise ValueError("Transmission distance must be finite and nonnegative")
        with self.connection:
            row = self.connection.execute(
                """INSERT INTO manual_swatches
                    (source_id, manufacturer, name, filament_type, l, a, b,
                     hex_color, transmission_distance)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    manufacturer=excluded.manufacturer, name=excluded.name,
                    filament_type=excluded.filament_type, l=excluded.l,
                    a=excluded.a, b=excluded.b, hex_color=excluded.hex_color,
                    transmission_distance=excluded.transmission_distance
                RETURNING id""",
                (source_id, *self._values(color), transmission_distance),
            ).fetchone()
        return int(row[0])

    def delete_manual(self, manual_id: int) -> None:
        with self.connection:
            self.connection.execute(
                "DELETE FROM manual_swatches WHERE id = ?", (manual_id,)
            )

    def entries(self) -> list[CatalogueEntry]:
        """Read the effective catalogue, with manual measurements taking priority."""
        rows = self.connection.execute("SELECT * FROM filament_colors ORDER BY id")
        return [self._entry(row) for row in rows]

    def search(
        self,
        q: str = "",
        brand: str = "",
        filament_type: str = "",
        include_manual: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CatalogueEntry], int]:
        """Search active swatches, returning one page and the total matching count."""
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Limit must be 1–100 and offset must be nonnegative")
        source = "filament_colors" if include_manual else f"({_SOURCE})"
        clauses = []
        values = []
        if brand.strip():
            clauses.append("casefold(manufacturer) = ?")
            values.append(brand.strip().casefold())
        if filament_type.strip():
            clauses.append(
                "(casefold(filament_type) = ? OR casefold(coalesce(parent_type, '')) = ?)"
            )
            values.extend([filament_type.strip().casefold()] * 2)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        order = "manufacturer COLLATE NOCASE, name COLLATE NOCASE, id"
        if not (query := q.strip().casefold()):
            # Both queries see the same snapshot during a concurrent refresh.
            with self.connection:
                self.connection.execute("BEGIN")
                total = self.connection.execute(
                    f"SELECT count(*) FROM {source}{where}", values
                ).fetchone()[0]
                rows = self.connection.execute(
                    f"SELECT * FROM {source}{where} ORDER BY {order} LIMIT ? OFFSET ?",
                    (*values, limit, offset),
                ).fetchall()
            return [self._entry(row) for row in rows], total

        # Score candidates once and return the total even when the page is empty.
        rows = self.connection.execute(
            f"""
            WITH ranked AS MATERIALIZED (
                SELECT *, search_rank(?, name, manufacturer, filament_type,
                                      parent_type, hex_color) AS rank
                FROM {source}{where}
            )
            SELECT page.*, totals.total
            FROM (SELECT count(*) AS total FROM ranked WHERE rank IS NOT NULL) totals
            LEFT JOIN (
                SELECT * FROM ranked WHERE rank IS NOT NULL
                ORDER BY rank, {order} LIMIT ? OFFSET ?
            ) page ON TRUE
            ORDER BY rank, {order}
            """,
            (query, *values, limit, offset),
        ).fetchall()
        return [self._entry(row) for row in rows if row["id"] is not None], rows[0]["total"]

    @staticmethod
    def _entry(row: sqlite3.Row) -> CatalogueEntry:
        return CatalogueEntry(
            id=row["id"],
            source_id=row["source_id"],
            origin=row["origin"],
            color=FilamentColor(
                row["manufacturer"],
                row["name"],
                row["filament_type"],
                Lab(row["l"], row["a"], row["b"]) if row["l"] is not None else None,
                row["hex_color"],
            ),
            last_synced=row["last_synced"],
            transmission_distance=row["transmission_distance"],
            parent_type=row["parent_type"],
        )
