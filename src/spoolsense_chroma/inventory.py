"""Access to one operator-configured Spoolman inventory."""

import hashlib
import json
import math
import os
import re
from collections.abc import Callable
from time import monotonic

import httpx

_MAX_BYTES = 2 * 1024 * 1024
_FILTERS = {
    "q": "filament.name",
    "brand": "filament.vendor.name",
    "material": "filament.material",
}
_SCOPES = ("spool", "filament")
_OPTICS = ("hex", "td")
_ACTIVE_PAGE_SIZE = 100
_ACTIVE_SCAN_LIMIT = 10000
_ACTIVE_SCAN_SECONDS = 15
_SPOOL_ID_QUERY = re.compile(r"id:\s*([1-9][0-9]{0,17})", re.IGNORECASE)
_CATALOG_COLOR_QUERY = re.compile(r"#[a-fA-F0-9]{6}")


class InventoryError(Exception):
    status_code = 502


class InventoryConfigurationError(InventoryError):
    status_code = 503


class InventoryUnavailable(InventoryError):
    pass


class InventoryNotFound(InventoryError):
    status_code = 404


class InventoryConflict(InventoryError):
    status_code = 409


class InventorySpoolArchived(InventoryConflict):
    pass


class InventoryPatchRejected(InventoryError):
    """Spoolman explicitly rejected the spool PATCH before its read-back."""

    def __init__(self, remote_status: int):
        if remote_status == 404:
            self.status_code = 404
        elif remote_status in (409, 412):
            self.status_code = 409
        message = f"Spoolman rejected the spool update (HTTP {remote_status})."
        if remote_status in (401, 403):
            message += " Check the server credentials."
        super().__init__(message)


def _rgb(value: object, *, allow_opaque_alpha: bool = False) -> str | None:
    if not isinstance(value, str):
        return None
    rgb = value.removeprefix("#").upper()
    if allow_opaque_alpha and len(rgb) == 8 and rgb.endswith("FF"):
        rgb = rgb[:6]
    return "#" + rgb if re.fullmatch("[0-9A-F]{6}", rgb) else None


def _catalog_color(filament: dict) -> str | None:
    if filament.get("multi_color_hexes"):
        return None
    return _rgb(filament.get("color_hex"), allow_opaque_alpha=True)


def _number(value: object) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _label(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def normalize_inventory_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = httpx.URL(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.host
            or parsed.userinfo
            or "?" in url
            or "#" in url
            or any(c.isspace() or ord(c) < 32 for c in url)
            or parsed.path.rstrip("/").endswith("/api/v1/api/v1")
        ):
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        raise InventoryConfigurationError(
            "Supply an HTTP(S) Spoolman service URL without credentials, query or fragment."
        ) from None
    return str(parsed).rstrip("/").removesuffix("/api/v1")


def inventory_field_mapping() -> dict:
    fields = {
        (scope, purpose): key
        for scope in _SCOPES
        for purpose in _OPTICS
        if (
            key := os.environ.get(
                f"CHROMA_SPOOLMAN_{scope.upper()}_{purpose.upper()}_FIELD"
            )
        )
    }
    return fields


class SpoolmanClient:
    def __init__(
        self,
        url: str | None = None,
        *,
        token: str | None = None,
        fields: dict[tuple[str, str], str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.auth_configured = bool(token)
        self.configured = bool(url)
        self._fields = dict(fields or {})
        self._http = None
        if not self.configured:
            return

        base = normalize_inventory_url(url)
        self._namespace = "spoolman:" + hashlib.sha256(base.encode()).hexdigest()[:16]
        if any(
            scope not in _SCOPES
            or purpose not in _OPTICS
            or not re.fullmatch("[a-z0-9_]{1,64}", field)
            for (scope, purpose), field in self._fields.items()
        ):
            raise InventoryConfigurationError("Invalid Spoolman custom-field mapping.")
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if token:
            if not re.fullmatch(r"[\x21-\x7e]+", token):
                raise InventoryConfigurationError("Invalid Spoolman bearer token.")
            headers["Authorization"] = "Bearer " + token
        self._http = httpx.Client(
            base_url=base + "/api/v1/",
            headers=headers,
            transport=transport,
            trust_env=False,
            timeout=5.0,
            follow_redirects=False,
        )

    @classmethod
    def from_env(cls, *, transport: httpx.BaseTransport | None = None):
        fields = inventory_field_mapping()
        return cls(
            os.environ.get("CHROMA_SPOOLMAN_URL"),
            token=os.environ.get("CHROMA_SPOOLMAN_TOKEN"),
            fields=fields,
            transport=transport,
        )

    def close(self) -> None:
        if self._http is not None:
            self._http.close()

    def _get(
        self, path: str, params: dict | None = None
    ) -> tuple[object, httpx.Headers]:
        return self._request("GET", path, params=params)

    def _request(
        self, method: str, path: str, *, params: dict | None = None, payload=None
    ) -> tuple[object, httpx.Headers]:
        if self._http is None:
            raise InventoryConfigurationError("Spoolman is not configured.")
        try:
            started = monotonic()
            with self._http.stream(
                method, path, params=params, json=payload
            ) as response:
                if method == "PATCH" and 400 <= response.status_code < 500:
                    raise InventoryPatchRejected(response.status_code)
                if response.status_code == 404 and path.startswith("spool/"):
                    raise InventoryNotFound("Spoolman resource was not found.")
                if response.status_code in (401, 403):
                    raise InventoryUnavailable(
                        "Spoolman denied access. Check the server credentials."
                    )
                if response.status_code in (409, 412):
                    raise InventoryConflict("Spoolman reported a conflicting change.")
                if response.status_code != 200:
                    raise InventoryUnavailable(
                        f"Spoolman returned HTTP {response.status_code}."
                    )
                # Request identity encoding so the byte budget covers the decoded JSON too.
                if (
                    response.headers.get("content-encoding", "identity").lower()
                    != "identity"
                ):
                    raise InventoryUnavailable(
                        "Spoolman returned an unsupported content encoding."
                    )
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > _MAX_BYTES:
                        raise InventoryUnavailable(
                            "Spoolman response exceeds the 2 MiB limit."
                        )
                    if monotonic() - started > 10:
                        raise InventoryUnavailable("Spoolman request timed out.")
                    body.extend(chunk)
                return json.loads(body), response.headers
        except (httpx.HTTPError, OSError):
            raise InventoryUnavailable(
                "Could not reach Spoolman. Check the connection and server settings."
            ) from None
        except (ValueError, RecursionError):
            raise InventoryUnavailable("Spoolman returned invalid JSON.") from None

    def status(self) -> dict:
        if self.configured:
            payload, _ = self._get("health")
            if not isinstance(payload, dict) or payload.get("status") != "healthy":
                raise InventoryUnavailable("Spoolman did not report healthy status.")
            # Health can be public even when a reverse proxy restricts inventory.
            page, _ = self._get("spool", {"limit": 1, "allow_archived": "false"})
            if not isinstance(page, list) or len(page) > 1:
                raise InventoryUnavailable("Spoolman returned an invalid search page.")
        return {
            "configured": self.configured,
            "available": self.configured,
            "auth_configured": self.auth_configured,
        }

    def _field_definitions(self) -> tuple[dict, list[str]]:
        supported = {}
        warnings = []
        for scope in _SCOPES:
            mappings = [
                (purpose, key)
                for (s, purpose), key in self._fields.items()
                if s == scope
            ]
            if not mappings:
                continue
            try:
                definitions, _ = self._get("field/" + scope)
            except InventoryError:
                warnings.append(f"Could not read Spoolman {scope} field definitions.")
                continue
            if not isinstance(definitions, list):
                warnings.append(f"Invalid Spoolman {scope} field definitions.")
                continue
            for purpose, key in mappings:
                definition = next(
                    (
                        item
                        for item in definitions
                        if isinstance(item, dict)
                        and item.get("key") == key
                        and item.get("entity_type") == scope
                    ),
                    {},
                )
                field_type = definition.get("field_type")
                if purpose == "hex":
                    valid = field_type == "text"
                else:
                    valid = field_type in ("float", "integer") and definition.get(
                        "unit"
                    ) in (None, "", "mm")
                if valid:
                    supported[(scope, purpose)] = (key, field_type)
                else:
                    warnings.append(
                        f"Missing or incompatible {scope} field for measured {purpose.upper()}."
                    )
        return supported, warnings

    def _normalize(
        self, record: object, definitions: dict, warnings: list[str]
    ) -> dict:
        if not isinstance(record, dict) or not isinstance(record.get("filament"), dict):
            raise InventoryUnavailable("Spoolman returned an invalid spool record.")
        filament = record["filament"]
        spool_id, filament_id = record.get("id"), filament.get("id")
        if any(type(i) is not int or i < 1 for i in (spool_id, filament_id)):
            raise InventoryUnavailable(
                "Spoolman returned an invalid spool or filament ID."
            )
        warnings = list(warnings)
        catalog_hex = _catalog_color(filament)
        if filament.get("multi_color_hexes"):
            warnings.append("Multicolor filament has no single catalogue color.")
        elif catalog_hex is None:
            warnings.append("Filament has no usable single catalogue color.")
        vendor = filament.get("vendor")
        result = {
            "source": "spoolman",
            "spool_id": spool_id,
            "filament_id": filament_id,
            "spool_scope_id": f"{self._namespace}:spool:{spool_id}",
            "filament_scope_id": f"{self._namespace}:filament:{filament_id}",
            "name": _label(filament.get("name")),
            "manufacturer": _label(vendor.get("name"))
            if isinstance(vendor, dict)
            else None,
            "material": _label(filament.get("material")),
            "catalog_hex": catalog_hex,
            "measured_hex": None,
            "measured_hex_scope": None,
            "td_mm": None,
            "td_scope": None,
            "remaining_weight_g": _number(record.get("remaining_weight")),
            "warnings": warnings,
        }
        for purpose, output, provenance in (
            ("hex", "measured_hex", "measured_hex_scope"),
            ("td", "td_mm", "td_scope"),
        ):
            for scope, entity in (("spool", record), ("filament", filament)):
                definition = definitions.get((scope, purpose))
                extras = entity.get("extra")
                if definition is None or not isinstance(extras, dict):
                    continue
                key, field_type = definition
                encoded = extras.get(key)
                if encoded is None:
                    continue
                try:
                    value = json.loads(encoded) if isinstance(encoded, str) else None
                except (ValueError, RecursionError):
                    value = None
                if field_type == "integer" and type(value) is not int:
                    value = None
                parsed = _rgb(value) if purpose == "hex" else _number(value)
                if parsed is not None:
                    result[output], result[provenance] = parsed, scope
                    break
                warnings.append(f"Invalid measured {purpose.upper()} value on {scope}.")
        return result

    def search(
        self,
        q: str = "",
        brand: str = "",
        material: str = "",
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError(
                "Spool search requires a limit of 1–100 and a nonnegative offset."
            )
        filters = {}
        for field, value in (("q", q), ("brand", brand), ("material", material)):
            if value and value.strip():
                if len(value) > 256:
                    raise ValueError(
                        "Spool search filters support up to 256 characters."
                    )
                filters[_FILTERS[field]] = value.strip()
        query = q.strip()
        id_match = _SPOOL_ID_QUERY.fullmatch(query)
        color_match = _CATALOG_COLOR_QUERY.fullmatch(query)
        if id_match or color_match:
            del filters["filament.name"]
            if id_match:
                spool_id = int(id_match[1])
                row = self._search_spool_id(spool_id, filters)
                rows = [row] if row is not None and offset == 0 else []
                return self._search_response(
                    rows, total=int(row is not None), has_more=False
                )
            return self._search_catalog_color(query.upper(), filters, limit, offset)

        params = {
            **filters,
            "limit": limit,
            "offset": offset,
            "sort": "id:asc",
            "allow_archived": "false",
        }
        rows, headers = self._get("spool", params)
        if not isinstance(rows, list) or len(rows) > limit:
            raise InventoryUnavailable("Spoolman returned an invalid search page.")
        raw_count = headers.get("x-total-count", "")
        total = int(raw_count) if re.fullmatch("[0-9]{1,18}", raw_count) else None
        has_more = bool(rows) and (
            offset + len(rows) < total if total is not None else len(rows) == limit
        )
        return self._search_response(rows, total=total, has_more=has_more)

    def _search_response(
        self, rows: list, *, total: int | None, has_more: bool
    ) -> dict:
        definitions, warnings = self._field_definitions() if rows else ({}, [])
        spools = [self._normalize(row, definitions, warnings) for row in rows]
        return {"spools": spools, "total": total, "has_more": has_more}

    def _search_spool_id(self, spool_id: int, filters: dict[str, str]) -> dict | None:
        try:
            requested = self.raw_spool(spool_id)
        except InventoryNotFound:
            return None
        if requested.get("archived", False) is not False:
            return None
        if not filters:
            return requested
        # The detail endpoint has no filters. Reuse the catalogue's vendor and
        # material semantics by looking for this ID in its filtered list.
        for page in self.active_spool_pages(filters=filters):
            for row in page:
                if row["id"] == spool_id:
                    return row
                if row["id"] > spool_id:
                    return None
        return None

    def _search_catalog_color(
        self,
        color: str,
        filters: dict[str, str],
        limit: int,
        offset: int,
    ) -> dict:
        rows = []
        matched = 0
        for page in self.active_spool_pages(filters=filters):
            for spool in page:
                filament = spool.get("filament")
                if not isinstance(filament, dict):
                    raise InventoryUnavailable(
                        "Spoolman returned an invalid spool record."
                    )
                if _catalog_color(filament) != color:
                    continue
                matched += 1
                if matched > offset + limit:
                    return self._search_response(rows, total=None, has_more=True)
                if matched > offset:
                    rows.append(spool)
        return self._search_response(rows, total=matched, has_more=False)

    def active_spool_pages(
        self, *, filters: dict[str, str] | None = None, require_total: bool = False,
        deadline: float | None = None,
    ):
        """Read bounded pages of active Spoolman records in stable ID order."""
        page_size = _ACTIVE_PAGE_SIZE
        previous_id = 0
        last_count = None
        if deadline is None:
            deadline = monotonic() + _ACTIVE_SCAN_SECONDS
        for offset in range(0, _ACTIVE_SCAN_LIMIT, page_size):
            if monotonic() > deadline:
                raise InventoryUnavailable("The Spoolman inventory search timed out.")
            rows, headers = self._get(
                "spool",
                {
                    **(filters or {}),
                    "allow_archived": "false",
                    "sort": "id:asc",
                    "limit": page_size,
                    "offset": offset,
                },
            )
            if monotonic() > deadline:
                raise InventoryUnavailable("The Spoolman inventory search timed out.")
            if not isinstance(rows, list) or len(rows) > page_size:
                raise InventoryUnavailable(
                    "Spoolman returned an invalid inventory page."
                )
            active = []
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or type(row.get("id")) is not int
                    or row["id"] <= previous_id
                ):
                    raise InventoryUnavailable(
                        "Spoolman returned an inconsistent inventory page."
                    )
                previous_id = row["id"]
                if row.get("archived", False) is False:
                    active.append(row)
            count = headers.get("x-total-count")
            if count is None and require_total:
                raise InventoryUnavailable("Spoolman omitted the inventory count.")
            if count is not None:
                if not re.fullmatch(r"[0-9]{1,18}", count):
                    raise InventoryUnavailable(
                        "Spoolman returned an invalid inventory count."
                    )
                total = int(count)
                if (
                    (last_count is not None and last_count != total)
                    or offset + len(rows) > total
                    or (len(rows) != page_size and offset + len(rows) != total)
                ):
                    raise InventoryUnavailable(
                        "The Spoolman inventory changed while reading pages."
                    )
                last_count = total
            yield active
            if count is None and len(rows) < page_size:
                return
            if count is not None and offset + len(rows) == last_count:
                return
        raise InventoryUnavailable(
            "The Spoolman inventory exceeds the bounded search limit. Try narrower filters."
        )

    def active_spool_snapshot(self, *, identity: Callable[[dict], object]) -> list[dict]:
        """Read a complete active inventory and check any paged result a second time."""
        deadline = monotonic() + _ACTIVE_SCAN_SECONDS
        try:
            pages = list(self.active_spool_pages(require_total=True, deadline=deadline))
            rows = [row for page in pages for row in page]
            if len(pages) > 1:
                # Matching totals and sorted IDs alone cannot detect one spool
                # becoming inactive while another becomes active between pages.
                observed = [(row["id"], identity(row)) for row in rows]
                confirmed = [
                    (row["id"], identity(row))
                    for page in self.active_spool_pages(require_total=True, deadline=deadline)
                    for row in page
                ]
                if observed != confirmed:
                    raise InventoryUnavailable("The Spoolman inventory changed while reading pages.")
            return rows
        except InventoryUnavailable as exc:
            raise InventoryUnavailable(
                "Could not read the complete Spoolman inventory for RFID lookup. Choose the spool manually."
            ) from exc

    def server_version(self) -> tuple[int, int, int]:
        payload, _ = self._get("info")
        version = payload.get("version") if isinstance(payload, dict) else None
        match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version) if isinstance(version, str) else None
        if not match:
            raise InventoryUnavailable("Could not determine the Spoolman version before saving.")
        return tuple(int(part) for part in match.groups())

    @property
    def namespace(self) -> str:
        if self._http is None:
            raise InventoryConfigurationError("Spoolman is not configured.")
        return self._namespace

    def spool_fields(self) -> list[dict]:
        fields, _ = self._get("field/spool")
        if not isinstance(fields, list) or not all(isinstance(f, dict) for f in fields):
            raise InventoryUnavailable("Spoolman returned invalid spool fields.")
        return fields

    def create_spool_field(self, key: str, definition: dict) -> None:
        self._request("POST", f"field/spool/{key}", payload=definition)

    def patch_spool_extras(self, spool_id: int, extras: dict) -> None:
        self._request("PATCH", f"spool/{spool_id}", payload={"extra": extras})

    def raw_spool(self, spool_id: int) -> dict:
        if type(spool_id) is not int or spool_id < 1:
            raise ValueError("Spool ID must be a positive integer.")
        payload, _ = self._get(f"spool/{spool_id}")
        if (
            not isinstance(payload, dict)
            or type(payload.get("id")) is not int
            or payload["id"] != spool_id
        ):
            raise InventoryUnavailable(
                "Spoolman returned a different spool ID than requested."
            )
        return payload

    def get_spool(self, spool_id: int) -> dict:
        return self.describe_active_spool(self.raw_spool(spool_id))

    def describe_active_spool(self, spool: dict) -> dict:
        archived = spool.get("archived", False)
        if archived is True:
            raise InventorySpoolArchived("The selected Spoolman spool is archived.")
        if archived is not False:
            raise InventoryConflict(
                "The selected Spoolman spool has invalid archive status."
            )
        return self._normalize(spool, *self._field_definitions())
