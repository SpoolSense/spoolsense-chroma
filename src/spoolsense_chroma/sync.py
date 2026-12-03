"""Refresh source-specific local filament catalogues."""

from __future__ import annotations

import gzip
import io
import json
import re
import sqlite3
import time
import zlib
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from uuid import uuid4

import httpx

from .colors import Lab
from .storage import ColorStore, FilamentColor

DEFAULT_SOURCE = "ofd"
CATALOGUES = {
    "ofd": {
        "name": "Open Filament Database",
        "url": "https://openfilamentdatabase.org/",
        "description": "Single-color product variants with catalogue hex colors and available transmission distances.",
    },
    "filamentcolors": {
        "name": "FilamentColors.xyz",
        "url": "https://filamentcolors.xyz/",
        "description": "Physical filament swatches with measured Lab colors where available.",
    },
}
_MULTICOLOR_NAME = re.compile(
    r"\b(?:(?:multi|dual|tri|bi)[ -]?colou?r(?:ed)?|rainbow|gradient|co[ -]?extruded)\b",
    re.IGNORECASE,
)
_OFD_URL = "https://api.openfilamentdatabase.org/json/all.json.gz"
_OFD_COMPRESSED_LIMIT = 16 * 1024 * 1024
_OFD_DECODED_LIMIT = 64 * 1024 * 1024
_ENDPOINT = "https://filamentcolors.xyz/api/swatch/"
_START = _ENDPOINT + "?page_size=100"
_TTL = timedelta(days=1)
_LEASE = timedelta(minutes=5)
_RETRY_COOLDOWN = timedelta(minutes=15)
_MAX_PAGES = 200
_MAX_ROWS = 20_000
_MAX_PAGE_BYTES = 4 * 1024 * 1024
_MAX_TOTAL_BYTES = 100 * 1024 * 1024
_PAGE_DELAY = 0.35
_TIMEOUT = httpx.Timeout(20.0, connect=10.0)


class SyncError(ValueError):
    """A refresh failed before publication."""


def _status(store: ColorStore) -> dict:
    row = store.connection.execute(
        """SELECT last_attempt, last_success, error, lease_until,
           (SELECT count(*) FROM synced_swatches WHERE active=1) AS count
           FROM catalogue_sync WHERE id=1"""
    ).fetchone()
    now = datetime.now(UTC)
    if row["lease_until"] and row["lease_until"] > now.isoformat():
        state = "syncing"
    elif row["error"]:
        state = "stale" if row["last_success"] or row["count"] else "error"
    elif row["last_success"]:
        age = now - datetime.fromisoformat(row["last_success"])
        state = "stale" if age >= _TTL else "ready"
    else:
        state = "stale" if row["count"] else "empty"
    return {
        key: row[key] for key in ("last_attempt", "last_success", "error", "count")
    } | {"state": state}


def catalogue_path(db_path: str | Path, source: str) -> Path:
    """Preserve the original FilamentColors database, with a sibling cache for OFD."""
    if source not in CATALOGUES:
        raise ValueError("Unknown catalogue source.")
    path = Path(db_path)
    if source == "filamentcolors":
        return path
    return path.with_name(f"{path.stem}.{source}{path.suffix}")


def get_sync_status(db_path: str | Path, source: str = "filamentcolors") -> dict:
    """Return source-only metadata, including while another process is refreshing."""
    db_path = catalogue_path(db_path, source)
    if not db_path.exists():
        return {
            "last_attempt": None,
            "last_success": None,
            "error": None,
            "count": 0,
            "state": "empty",
        }
    with ColorStore(db_path) as store:
        return _status(store)


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    delay = 2**attempt
    retry = response.headers.get("retry-after")
    if retry:
        try:
            seconds = int(retry)
        except ValueError:
            try:
                seconds = (
                    parsedate_to_datetime(retry) - datetime.now(UTC)
                ).total_seconds()
            except (ValueError, TypeError, OverflowError):
                seconds = 0
        if seconds > 30:
            raise SyncError(
                "Upstream requested a later retry. Try syncing again later."
            )
        delay = max(delay, seconds)
    return delay


def _fetch(client: httpx.Client, url: str, *, limit: int | None = None) -> bytes:
    if limit is None:
        limit = _MAX_PAGE_BYTES
    for attempt in range(3):
        try:
            with client.stream(
                "GET",
                url,
                timeout=_TIMEOUT,
                follow_redirects=False,
                headers={
                    "User-Agent": "SpoolSense-Chroma/0.1",
                    "Accept": "application/gzip"
                    if url == _OFD_URL
                    else "application/json",
                    "Accept-Encoding": "identity",
                },
            ) as response:
                if response.status_code == 200:
                    data = bytearray()
                    for chunk in response.iter_bytes(chunk_size=64 * 1024):
                        if len(data) + len(chunk) > limit:
                            raise SyncError("Upstream page exceeds the byte limit.")
                        data.extend(chunk)
                    return bytes(data)
                can_retry = (
                    response.status_code == 429 or 500 <= response.status_code <= 599
                )
                if not can_retry or attempt == 2:
                    raise SyncError(f"Upstream returned HTTP {response.status_code}.")
                delay = _retry_delay(response, attempt)
        except httpx.RequestError as exc:
            if attempt == 2:
                raise SyncError(
                    "Could not reach the upstream filament catalogue."
                ) from exc
            delay = 2**attempt
        time.sleep(delay)
    raise AssertionError("unreachable")


def _normalize(raw: dict) -> tuple[str, FilamentColor, dict]:
    if not isinstance(raw, dict) or type(raw.get("id")) is not int or raw["id"] < 1:
        raise SyncError("Upstream swatch is missing a valid ID.")
    try:
        if raw.get("published") is False:
            raise ValueError("Unpublished swatch")
        manufacturer = raw.get("manufacturer") or {}
        product = raw.get("filament_type") or {}
        coords = [raw.get(key) for key in ("lab_l", "lab_a", "lab_b")]
        lab = Lab(*map(float, coords)) if all(v is not None for v in coords) else None
        color = FilamentColor(
            manufacturer.get("name") or "Unknown manufacturer",
            raw["color_name"],
            product.get("name") or "Unknown type",
            lab,
            raw["hex_color"],
        )
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError) as exc:
        raise SyncError(f"Invalid color data for upstream swatch {raw['id']}.") from exc
    return str(raw["id"]), color, raw


def _valid_next(url: object) -> bool:
    if (
        not isinstance(url, str)
        or len(url) > 2048
        or not url.startswith(_ENDPOINT + "?")
    ):
        return False
    try:
        parts = httpx.URL(url)
    except httpx.InvalidURL:
        return False
    return (parts.scheme, parts.host, parts.path, parts.fragment) == (
        "https",
        "filamentcolors.xyz",
        "/api/swatch/",
        "",
    )


def _download(store: ColorStore, owner: str, client: httpx.Client) -> None:
    url = _START
    seen = set()
    size = rows = 0
    expected = None
    while url:
        if url in seen or len(seen) >= _MAX_PAGES:
            raise SyncError("Upstream pagination loop or page limit reached.")
        seen.add(url)
        data = _fetch(client, url)
        size += len(data)
        if size > _MAX_TOTAL_BYTES:
            raise SyncError("Upstream catalogue exceeds the byte limit.")
        page = json.loads(data)
        if not isinstance(page, dict) or not isinstance(page.get("results"), list):
            raise SyncError("Invalid upstream catalogue page.")
        count = page.get("count")
        if type(count) is not int or not 0 <= count <= _MAX_ROWS:
            raise SyncError("Invalid upstream swatch count.")
        if expected is not None and count != expected:
            raise SyncError("Upstream catalogue changed during pagination.")
        expected = count
        results = page["results"]
        rows += len(results)
        if len(results) > 100 or rows > count:
            raise SyncError("Upstream returned more swatches than expected.")
        if "next" not in page:
            raise SyncError("Missing upstream pagination link.")
        url = page["next"]
        if url is not None and (not results or not _valid_next(url)):
            raise SyncError("Invalid upstream pagination link.")
        now = datetime.now(UTC)
        with store.connection:
            renewed = store.connection.execute(
                "UPDATE catalogue_sync SET lease_until=? WHERE id=1 AND owner=?",
                ((now + _LEASE).isoformat(), owner),
            )
            if renewed.rowcount != 1:
                raise SyncError("Another process took over the catalogue refresh.")
        store.stage_swatches((_normalize(raw) for raw in results), now.isoformat())
        if url:
            time.sleep(_PAGE_DELAY)
    if rows != expected:
        raise SyncError("Upstream returned an incomplete catalogue.")


def _ofd_index(snapshot: dict, field: str) -> dict:
    rows = snapshot[field]
    if not isinstance(rows, list) or not rows:
        raise SyncError(f"Missing OFD {field}.")
    index = {row["id"]: row for row in rows}
    if len(index) != len(rows):
        raise SyncError(f"Duplicate OFD {field} IDs.")
    return index


def _ofd_records(snapshot: dict):
    brands = _ofd_index(snapshot, "brands")
    products = _ofd_index(snapshot, "filaments")
    variants = snapshot["variants"]
    if not isinstance(variants, list) or not 0 < len(variants) <= 100_000:
        raise SyncError("Invalid OFD variant count.")
    for variant in variants:
        product = products[variant["filament_id"]]
        traits = variant.get("traits", {})
        if not isinstance(traits, dict):
            raise SyncError("Invalid OFD variant traits.")
        if (
            len(variant.get("color_hexes", [])) > 1
            or traits.get("gradual_color_change")
            or traits.get("coextruded")
            or _MULTICOLOR_NAME.search(f"{product['name']} {variant['name']}")
        ):
            continue
        brand = brands[product["brand_id"]]
        name = variant["name"]
        line = product["name"]
        if not isinstance(name, str) or not name.strip() or not isinstance(line, str):
            raise SyncError("Invalid OFD product or variant name.")
        color = FilamentColor(
            brand["name"],
            f"{line} {name}".strip(),
            product["material"],
            None,
            variant["color_hex"],
        )
        yield variant["uuid"], color, variant


def _download_ofd(store: ColorStore, client: httpx.Client) -> None:
    packed = _fetch(client, _OFD_URL, limit=_OFD_COMPRESSED_LIMIT)
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
            decoded = stream.read(_OFD_DECODED_LIMIT + 1)
        if len(decoded) > _OFD_DECODED_LIMIT:
            raise SyncError("OFD snapshot exceeds the decoded byte limit.")
        records = _ofd_records(json.loads(decoded))
        del decoded
        store.stage_swatches(records, datetime.now(UTC).isoformat())
    except (OSError, EOFError, zlib.error, KeyError, TypeError) as exc:
        raise SyncError("Invalid OFD catalogue snapshot.") from exc


def sync_catalogue(
    db_path: str | Path,
    force: bool = False,
    client: httpx.Client | None = None,
    *,
    source: str = "filamentcolors",
) -> dict:
    """Fetch a complete snapshot. On failure, keep the cached swatches and return status."""
    db_path = catalogue_path(db_path, source)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    owner = uuid4().hex
    with ColorStore(db_path) as store:
        with store.connection:
            store.connection.execute("BEGIN IMMEDIATE")
            status = _status(store)
            now = datetime.now(UTC)
            if status["state"] == "syncing":
                return status
            if not force:
                if status["state"] == "ready":
                    return status
                if (
                    status["error"]
                    and status["last_attempt"]
                    and now - datetime.fromisoformat(status["last_attempt"])
                    < _RETRY_COOLDOWN
                ):
                    return status
            store.connection.execute(
                "UPDATE catalogue_sync SET last_attempt=?, owner=?, lease_until=?, error=NULL WHERE id=1",
                (now.isoformat(), owner, (now + _LEASE).isoformat()),
            )
        try:
            with nullcontext(client) if client is not None else httpx.Client() as http:
                if source == "ofd":
                    _download_ofd(store, http)
                else:
                    _download(store, owner, http)
            with store.connection:
                updated = store.connection.execute(
                    """UPDATE catalogue_sync SET last_success=?, error=NULL, owner=NULL,
                       lease_until=NULL WHERE id=1 AND owner=?""",
                    (datetime.now(UTC).isoformat(), owner),
                )
                if updated.rowcount != 1:
                    raise SyncError("Another process took over the catalogue refresh.")
                store.publish_staged()
        except (ValueError, OverflowError, RecursionError, sqlite3.Error) as exc:
            error = (
                str(exc)
                if isinstance(exc, SyncError)
                else "Could not validate or store the upstream catalogue."
            )
            with store.connection:
                store.connection.execute(
                    "UPDATE catalogue_sync SET error=?, owner=NULL, lease_until=NULL WHERE id=1 AND owner=?",
                    (error, owner),
                )
        return _status(store)
