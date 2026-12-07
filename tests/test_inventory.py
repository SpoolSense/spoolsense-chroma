import json
import re

import httpx
import pytest

from spoolsense_chroma import inventory
from spoolsense_chroma.inventory import (
    InventoryConfigurationError,
    InventoryNotFound,
    InventoryUnavailable,
    SpoolmanClient,
)


def spool(**changes):
    return {
        "id": 17,
        "filament": {
            "id": 3,
            "name": "Mint",
            "material": "PLA",
            "vendor": {"name": "Vendor"},
            "color_hex": "aaccbb",
        },
        "remaining_weight": 0,
        **changes,
    }


def test_read_only_queries_and_shape(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request.url)
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.headers["Accept-Encoding"] == "identity"
        assert all(
            0 < timeout <= 5 for timeout in request.extensions["timeout"].values()
        )
        assert request.url.host == "inventory.invalid"
        if request.url.path.endswith("health"):
            return httpx.Response(200, json={"status": "healthy"})
        if request.url.path.endswith("/17"):
            return httpx.Response(200, json=spool())
        return httpx.Response(200, json=[spool()], headers={"x-total-count": "27"})

    monkeypatch.setenv("CHROMA_SPOOLMAN_URL", "https://inventory.invalid/proxy/api/v1/")
    monkeypatch.setenv("CHROMA_SPOOLMAN_TOKEN", "test-token")
    client = SpoolmanClient.from_env(transport=httpx.MockTransport(respond))
    assert calls == []
    assert client.status() == {
        "configured": True,
        "available": True,
        "auth_configured": True,
    }
    page = client.search("Mint", "Vendor", "PLA", limit=5, offset=10)
    result = client.get_spool(17)
    client.close()
    assert page == {"spools": [result], "total": 27, "has_more": True}
    assert [url.path for url in calls] == [
        "/proxy/api/v1/health",
        "/proxy/api/v1/spool",
        "/proxy/api/v1/spool",
        "/proxy/api/v1/spool/17",
    ]
    assert calls[1].params["limit"] == "1"
    assert dict(calls[2].params) == {
        "filament.name": "Mint",
        "filament.vendor.name": "Vendor",
        "filament.material": "PLA",
        "limit": "5",
        "offset": "10",
        "allow_archived": "false",
        "sort": "id:asc",
    }
    assert re.fullmatch("spoolman:[0-9a-f]{16}:spool:17", result["spool_scope_id"])
    assert result == {
        "source": "spoolman",
        "spool_id": 17,
        "filament_id": 3,
        "spool_scope_id": result["spool_scope_id"],
        "filament_scope_id": result["spool_scope_id"].replace(
            ":spool:17", ":filament:3"
        ),
        "name": "Mint",
        "manufacturer": "Vendor",
        "material": "PLA",
        "catalog_hex": "#AACCBB",
        "measured_hex": None,
        "measured_hex_scope": None,
        "td_mm": None,
        "td_scope": None,
        "remaining_weight_g": 0.0,
        "warnings": [],
    }


def test_namespaces_match_root_and_api_urls_but_separate_instances():
    def identity(url, token):
        client = SpoolmanClient(
            url,
            token=token,
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=spool())
            ),
        )
        return client.get_spool(17)["spool_scope_id"]

    root = identity("https://one.invalid/path", "first")
    assert root == identity("https://one.invalid/path/api/v1/", "second")
    assert root != identity("https://one.invalid/elsewhere", "first")
    assert root != identity("https://two.invalid/path", "first")


def test_search_by_exact_spool_id_skips_archived_and_missing_spools():
    calls = []

    def respond(request):
        assert request.method == "GET"
        calls.append(request.url)
        spool_id = int(request.url.path.rsplit("/", 1)[1])
        if spool_id == 19:
            return httpx.Response(404)
        return httpx.Response(200, json=spool(id=spool_id, archived=spool_id == 18))

    client = SpoolmanClient(
        "https://inventory.invalid", transport=httpx.MockTransport(respond)
    )
    assert [row["spool_id"] for row in client.search(" ID:17 ")["spools"]] == [17]
    assert client.search("id:17", offset=1) == {
        "spools": [],
        "total": 1,
        "has_more": False,
    }
    for spool_id in (18, 19):
        assert client.search(f"id:{spool_id}") == {
            "spools": [],
            "total": 0,
            "has_more": False,
        }
    assert [url.path for url in calls] == [
        "/api/v1/spool/17",
        "/api/v1/spool/17",
        "/api/v1/spool/18",
        "/api/v1/spool/19",
    ]
    assert all(not url.params for url in calls)


def test_exact_id_search_respects_vendor_and_material_filters():
    calls = []

    def respond(request):
        assert request.method == "GET"
        calls.append(request.url)
        if request.url.path.endswith("/17"):
            return httpx.Response(200, json=spool())
        assert request.url.params["filament.vendor.name"] == '"Vendor",Other'
        assert request.url.params["allow_archived"] == "false"
        assert "filament.name" not in request.url.params
        material = request.url.params["filament.material"]
        rows = [spool()] if material == '"PLA"' else [spool(id=18)]
        return httpx.Response(200, json=rows, headers={"x-total-count": "1"})

    client = SpoolmanClient(
        "https://inventory.invalid", transport=httpx.MockTransport(respond)
    )
    assert [
        row["spool_id"]
        for row in client.search("id:17", '"Vendor",Other', '"PLA"')["spools"]
    ] == [17]
    assert client.search("id:17", '"Vendor",Other', '"PETG"') == {
        "spools": [],
        "total": 0,
        "has_more": False,
    }
    assert [url.path for url in calls] == [
        "/api/v1/spool/17",
        "/api/v1/spool",
        "/api/v1/spool/17",
        "/api/v1/spool",
    ]


def test_exact_catalogue_color_paginates_filtered_active_matches():
    catalogue = []
    for spool_id in range(1, 104):
        item = spool(
            id=spool_id, archived=spool_id == 2, extra={"color_field": '"aaccbb"'}
        )
        item["filament"]["color_hex"] = (
            "aaccbbFF"
            if spool_id in (2, 4, 7, 101, 103)
            else "aaccbb00"
            if spool_id == 3
            else "aaccbc"
        )
        if spool_id == 4:
            item["filament"]["multi_color_hexes"] = "aaccbb,ff0000"
        catalogue.append(item)
    offsets = []

    def respond(request):
        assert request.method == "GET"
        if request.url.path.endswith("/field/spool"):
            return httpx.Response(
                200,
                json=[
                    {"key": "color_field", "entity_type": "spool", "field_type": "text"}
                ],
            )
        assert request.url.path.endswith("/spool")
        assert request.url.params["filament.vendor.name"] == "Vendor"
        assert request.url.params["filament.material"] == "PLA"
        assert request.url.params["allow_archived"] == "false"
        assert request.url.params["sort"] == "id:asc"
        assert (
            "filament.name" not in request.url.params
            and "color_hex" not in request.url.params
        )
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        limit = int(request.url.params["limit"])
        return httpx.Response(
            200,
            json=catalogue[offset : offset + limit],
            headers={"x-total-count": "103"},
        )

    client = SpoolmanClient(
        "https://inventory.invalid",
        fields={("spool", "hex"): "color_field"},
        transport=httpx.MockTransport(respond),
    )
    first = client.search("#aaccbb", "Vendor", "PLA", limit=1)
    assert [row["spool_id"] for row in first["spools"]] == [7]
    assert first["total"] is None and first["has_more"]
    second = client.search("#AACCBB", "Vendor", "PLA", limit=2, offset=1)
    assert [row["spool_id"] for row in second["spools"]] == [101, 103]
    assert second["total"] == 3 and not second["has_more"]
    assert offsets == [0, 100, 0, 100]


def test_catalogue_color_search_fails_clearly_if_scan_limit_is_reached(monkeypatch):
    monkeypatch.setattr(inventory, "_ACTIVE_SCAN_LIMIT", 100)
    counts = []

    def respond(request):
        counts.append(int(request.url.params["offset"]))
        return httpx.Response(
            200,
            json=[spool(id=spool_id) for spool_id in range(1, 101)],
            headers={"x-total-count": "110"},
        )

    client = SpoolmanClient(
        "https://inventory.invalid", transport=httpx.MockTransport(respond)
    )
    with pytest.raises(InventoryUnavailable, match="bounded search limit"):
        client.search("#FF3322")
    assert counts == [0]


@pytest.mark.parametrize(
    ("scope_hex", "scope_td", "expected_hex", "expected_td"),
    [
        ("spool", "filament", "#010203", 1.25),
        ("filament", "spool", "#050607", 0),
    ],
)
def test_optics_only_from_explicit_typed_fields(
    monkeypatch, scope_hex, scope_td, expected_hex, expected_td
):
    record = spool(extra={"other_key": "true"})
    record["filament"]["extra"] = {"user_color": '"050607"', "distance": "1.25"}
    if scope_hex == "spool":
        record["extra"]["user_color"] = '"#010203"'
    if scope_td == "spool":
        record["extra"]["distance"] = "0"
    requests = []

    def respond(request):
        path = request.url.path
        requests.append(path)
        if path.endswith("/17"):
            return httpx.Response(200, json=record)
        entity = path.rsplit("/", 1)[1]
        return httpx.Response(
            200,
            json=[
                {"key": "user_color", "entity_type": entity, "field_type": "text"},
                {
                    "key": "distance",
                    "entity_type": entity,
                    "field_type": "float",
                    "unit": "mm",
                },
            ],
        )

    for scope in ("SPOOL", "FILAMENT"):
        monkeypatch.setenv(f"CHROMA_SPOOLMAN_{scope}_HEX_FIELD", "user_color")
        monkeypatch.setenv(f"CHROMA_SPOOLMAN_{scope}_TD_FIELD", "distance")
    monkeypatch.setenv("CHROMA_SPOOLMAN_URL", "https://inventory.invalid")
    client = SpoolmanClient.from_env(transport=httpx.MockTransport(respond))
    row = client.get_spool(17)
    assert (row["measured_hex"], row["measured_hex_scope"]) == (expected_hex, scope_hex)
    assert (row["td_mm"], row["td_scope"]) == (expected_td, scope_td)
    assert row["catalog_hex"] == "#AACCBB"
    assert row["warnings"] == []
    assert requests == [
        "/api/v1/spool/17",
        "/api/v1/field/spool",
        "/api/v1/field/filament",
    ]
    assert "other_key" not in json.dumps(row)


@pytest.mark.parametrize(
    ("field_type", "unit", "encoded"),
    [
        ("text", "mm", '"1"'),
        ("float", "cm", "1"),
        ("float", "mm", "NaN"),
        ("float", None, "-1"),
        ("integer", None, "false"),
        ("integer", "mm", "1.25"),
        ("float", None, "1e9999"),
        ("float", "mm", '"1"'),
        ("float", "mm", "bad json"),
        ("float", "mm", 0),
    ],
)
def test_incompatible_optics_are_unknown_and_warning(field_type, unit, encoded):
    record = spool(extra={"distance": encoded})
    definition = {
        "key": "distance",
        "entity_type": "spool",
        "field_type": field_type,
        "unit": unit,
    }
    client = SpoolmanClient(
        "http://inventory.invalid",
        fields={("spool", "td"): "distance"},
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, json=[definition] if "/field/" in req.url.path else record
            )
        ),
    )
    row = client.get_spool(17)
    assert row["td_mm"] is None
    assert row["td_scope"] is None
    assert len(row["warnings"]) == 1


def test_missing_schema_preserves_native_inventory():
    client = SpoolmanClient(
        "http://inventory.invalid",
        fields={("spool", "hex"): "reading"},
        transport=httpx.MockTransport(
            lambda req: (
                httpx.Response(404, text="private field service")
                if "/field/" in req.url.path
                else httpx.Response(200, json=spool(extra={"reading": '"010203"'}))
            )
        ),
    )
    row = client.get_spool(17)
    assert row["measured_hex"] is None
    assert row["catalog_hex"] == "#AACCBB"
    assert row["warnings"] and "private field service" not in str(row["warnings"])


@pytest.mark.parametrize(
    ("filament", "expected"),
    [
        ({"color_hex": "FF0000FF"}, "#FF0000"),
        ({"color_hex": "FF000000"}, None),
        ({"color_hex": "zz00"}, None),
        ({"color_hex": "FF0000", "multi_color_hexes": "FF0000,00FF00"}, None),
        ({}, None),
    ],
)
def test_catalog_color_is_optional_single_rgb(filament, expected):
    client = SpoolmanClient(
        "http://inventory.invalid",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=spool(filament={"id": 3, **filament}))
        ),
    )
    row = client.get_spool(17)
    assert row["catalog_hex"] == expected
    assert bool(row["warnings"]) == (expected is None)
    assert row["name"] is row["manufacturer"] is row["material"] is None


@pytest.mark.parametrize(
    "url",
    [
        "ftp://private.invalid",
        "https://operator:password@private.invalid",
        "https://private.invalid/?token=secret",
        "https://private.invalid/#secret",
        "private.invalid",
        "https://private.invalid:bad",
        "http://private.invalid/\nsecret",
    ],
)
def test_invalid_url_is_redacted(url):
    with pytest.raises(InventoryConfigurationError) as caught:
        SpoolmanClient(url)
    assert "private" not in str(caught.value)
    assert "secret" not in str(caught.value)


def test_bad_token_and_mapping_are_redacted():
    for kwargs in [
        {"token": "secret\r\n"},
        {"fields": {("spool", "hex"): "secret:key"}},
    ]:
        with pytest.raises(InventoryConfigurationError) as caught:
            SpoolmanClient("http://private.invalid", **kwargs)
        assert "secret" not in str(caught.value)


def test_status_checks_protected_spool_endpoint():
    def respond(request):
        if request.url.path.endswith("health"):
            return httpx.Response(200, json={"status": "healthy"})
        return httpx.Response(401, text="private-token")

    client = SpoolmanClient(
        "http://private.invalid", transport=httpx.MockTransport(respond)
    )
    with pytest.raises(InventoryUnavailable, match="denied access") as caught:
        client.status()
    assert "private" not in str(caught.value)


def test_disabled_mode_makes_no_network_call():
    client = SpoolmanClient(
        transport=httpx.MockTransport(lambda req: pytest.fail(str(req)))
    )
    assert client.status() == {
        "configured": False,
        "available": False,
        "auth_configured": False,
    }
    with pytest.raises(InventoryConfigurationError):
        client.search()


@pytest.mark.parametrize(
    ("mode", "error"),
    [
        ("redirect", InventoryUnavailable),
        ("timeout", InventoryUnavailable),
        ("forbidden", InventoryUnavailable),
        ("malformed", InventoryUnavailable),
        ("wrong_id", InventoryUnavailable),
        ("gone", InventoryNotFound),
        ("large", InventoryUnavailable),
        ("invalid_id", InventoryUnavailable),
    ],
)
def test_errors_are_bounded_and_redacted(mode, error):
    calls = []

    def respond(request):
        calls.append(request)
        if mode == "timeout":
            raise httpx.ReadTimeout("private connection error")
        if mode == "large":
            return httpx.Response(200, content=b"0" * (2 * 1024 * 1024 + 1))
        return {
            "redirect": httpx.Response(
                302, headers={"location": "https://other.invalid"}
            ),
            "forbidden": httpx.Response(403, text="private data"),
            "malformed": httpx.Response(200, text="private data"),
            "wrong_id": httpx.Response(200, json=spool(id=16)),
            "invalid_id": httpx.Response(200, json=spool(filament={"id": False})),
            "gone": httpx.Response(404, text="private data"),
        }[mode]

    client = SpoolmanClient(
        "http://private.invalid",
        token="private-token",
        transport=httpx.MockTransport(respond),
    )
    with pytest.raises(error) as caught:
        client.get_spool(17)
    assert "private" not in str(caught.value)
    assert len(calls) == 1


def test_no_total_falls_back_to_page_length_and_rejects_oversized_page():
    client = SpoolmanClient(
        "http://inventory.invalid",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=[spool(), spool(id=18)])
        ),
    )
    assert client.search(limit=2)["has_more"] is True
    assert client.search(limit=5)["has_more"] is False
    assert client.search(limit=2)["total"] is None
    with pytest.raises(InventoryUnavailable, match="invalid search page"):
        client.search(limit=1)
