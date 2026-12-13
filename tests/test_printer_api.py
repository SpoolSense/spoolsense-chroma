import gzip
import json
import os
import stat
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from spoolsense_chroma import printer_api, printer_middleware
from spoolsense_chroma.inventory import SpoolmanClient
from spoolsense_chroma.inventory_api import InventoryAccess, SpoolmanNamespaceMismatch
from spoolsense_chroma.printer_api import InlineAssignmentChanged, PrinterAccess
from spoolsense_chroma.printer_inventory import PrinterSlot, PrinterSnapshot
from spoolsense_chroma.printer_settings import MAX_SETTINGS_BYTES, PrinterSettingsStore


class InventoryStub:
    def get_spool(self, *args, **kwargs):
        pytest.fail("An unresolved tray must not request a Spoolman spool")


def create_client(path, *, public=False, respond=None, inventory_access=None):
    def unexpected(_request):
        pytest.fail("This printer operation must not contact a provider")

    access = PrinterAccess(
        path,
        public=public,
        inventory=inventory_access if inventory_access is not None else InventoryStub(),
        transport=httpx.MockTransport(respond or unexpected),
    )
    app = FastAPI()
    app.include_router(access.router())
    return TestClient(app), access


def ha_config(*entities, **fields):
    return {
        "name": "Test Bambu",
        "provider": "home_assistant",
        "url": "https://home-assistant.invalid/proxy/",
        "entities": list(entities),
        "token": "fixture-ha-token",
        **fields,
    }


def save(client, *connections):
    result = client.post("/api/printers/settings", json={"connections": connections})
    assert result.status_code == 200, result.text
    return result.json()["connections"]


def test_settings_store_is_private_and_same_url_keeps_saved_token(tmp_path):
    db_path = tmp_path / "db"
    with create_client(db_path)[0] as client:
        assert client.get("/api/printers/settings").json()["connections"] == []
        [printer] = save(client, ha_config("sensor.tray_z", "sensor.tray_a"))
        printer_id = printer["id"]
        assert printer["url"] == "https://home-assistant.invalid/proxy"
        assert printer["entities"] == ["sensor.tray_z", "sensor.tray_a"]
        assert printer["auth_configured"]
        settings = client.get("/api/printers/settings")
        assert "fixture-ha-token" not in settings.text
        assert settings.headers["cache-control"] == "no-store"
        assert (
            client.get("/api/printers").json()["printers"][0]["status"] == "configured"
        )
        assert not db_path.exists()

    store_path = PrinterSettingsStore(db_path).path
    if os.name == "posix":
        assert stat.S_IMODE(store_path.stat().st_mode) == 0o600
    assert (
        json.loads(store_path.read_text())["connections"][0]["token"]
        == "fixture-ha-token"
    )
    with create_client(db_path)[0] as client:
        renamed = ha_config(
            "sensor.tray_z", id=printer_id, name="Renamed Bambu", token=""
        )
        [printer] = save(client, renamed)
        assert printer["auth_configured"] and printer["id"] == printer_id
        assert printer["name"] == "Renamed Bambu"
        [printer] = save(client, {**renamed, "token": "other-fixture"})
        assert printer["auth_configured"] and printer["id"] == printer_id
        [printer] = save(client, {**renamed, "clear_token": True})
        assert not printer["auth_configured"] and printer["id"] == printer_id
        [printer] = save(client, {**renamed, "token": "other-fixture"})
        assert printer["id"] == printer_id
        [printer] = save(client, {**renamed, "url": "https://other-ha.invalid"})
        assert not printer["auth_configured"] and printer["id"] != printer_id


def test_changing_destination_or_provider_invalidates_existing_inline_mapping(tmp_path):
    client, access = create_client(tmp_path / "db")
    with client:
        settings = {
            "name": "Fixture",
            "provider": "middleware",
            "url": "http://printer.invalid:5001",
        }
        [original] = save(client, settings)
        [same_destination] = save(
            client, {**settings, "id": original["id"], "url": settings["url"] + "/"}
        )
        assert same_destination["id"] == original["id"]

        replacement_url = "http://replacement.invalid:5001"
        [replacement] = save(
            client, {**settings, "id": original["id"], "url": replacement_url}
        )
        assert replacement["id"] != original["id"]
        assert client.get(f"/api/printers/{original['id']}/snapshot").status_code == 404
        with pytest.raises(InlineAssignmentChanged, match="removed or replaced"):
            access.verified_spool(original["id"], "T0")

        [different_provider] = save(
            client,
            ha_config("sensor.tray_one", id=replacement["id"], url=replacement_url),
        )
        assert different_provider["id"] not in {original["id"], replacement["id"]}
        with pytest.raises(InlineAssignmentChanged, match="removed or replaced"):
            access.verified_spool(replacement["id"], "T0")


def test_public_mode_never_reads_or_changes_preferences(tmp_path, monkeypatch):
    def forbidden(*_args):
        pytest.fail("Public mode must not access the printer settings store")

    monkeypatch.setattr(PrinterSettingsStore, "load", forbidden)
    monkeypatch.setattr(PrinterSettingsStore, "save", forbidden)
    with create_client(tmp_path / "db", public=True)[0] as client:
        for url in (
            "/api/printers",
            "/api/printers/settings",
            "/api/printers/ignored/snapshot",
        ):
            assert client.get(url).status_code == 403
        assert (
            client.post("/api/printers/settings", content=b"invalid body").status_code
            == 403
        )


def test_atomic_save_failure_keeps_previous_settings(tmp_path, monkeypatch):
    def fail(*_args):
        raise OSError("private file-system diagnostic")

    db_path = tmp_path / "db"
    with create_client(db_path)[0] as client:
        [printer] = save(client, ha_config("sensor.tray_one"))
        monkeypatch.setattr(os, "replace", fail)
        response = client.post("/api/printers/settings", json={"connections": []})
        assert response.status_code == 503
        assert "private file-system diagnostic" not in response.text
        assert client.get("/api/printers/settings").json()["connections"] == [printer]
    path = PrinterSettingsStore(db_path).path
    assert json.loads(path.read_text())["connections"][0]["id"] == printer["id"]
    assert list(tmp_path.iterdir()) == [path]


def test_invalid_settings_do_not_echo_credentials(tmp_path):
    with create_client(tmp_path / "db")[0] as client:
        for connections in (
            [ha_config("sensor.tray_one", token="fixture-ha-token\n")],
            [ha_config("sensor.tray_one", url="https://user:fixture-ha-token@invalid")],
            [ha_config("sensor.tray_one", "sensor.tray_one")],
            [ha_config("sensor.tray/../services")],
            [ha_config("sensor.tray_one"), ha_config("sensor.tray_one")],
            [ha_config("sensor.tray_one", clear_token=True)],
        ):
            response = client.post(
                "/api/printers/settings", json={"connections": connections}
            )
            assert response.status_code == 400
            assert "fixture-ha-token" not in response.text
        response = client.post(
            "/api/printers/settings", content=b"x" * (MAX_SETTINGS_BYTES + 1)
        )
        assert response.status_code == 413
        assert list(tmp_path.iterdir()) == []


def test_multiple_middleware_installations_report_the_missing_contract(tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == "GET" and request.url.path == "/api/printers"
        assert "authorization" not in request.headers
        return httpx.Response(404)

    with create_client(tmp_path / "db", respond=respond)[0] as client:
        printers = save(
            client,
            {
                "name": "Klipper one",
                "provider": "middleware",
                "url": "http://one.invalid:5001",
            },
            {
                "name": "Klipper two",
                "provider": "middleware",
                "url": "http://two.invalid:5001",
            },
        )
        assert printers[0]["id"] != printers[1]["id"]
        assert [
            printer["status"]
            for printer in client.get("/api/printers").json()["printers"]
        ] == ["configured", "configured"]
        assert not calls
        for printer in printers:
            response = client.get(f"/api/printers/{printer['id']}/snapshot")
            assert response.status_code == 200
            result = response.json()
            assert result["printer"]["name"] == printer["name"]
            assert result["status"] == "blocked"
            assert result["slots"] == []
            assert "#130" in result["message"]
        assert [call.url.host for call in calls] == ["one.invalid", "two.invalid"]


def tray_payload(entity, **changes):
    return {
        "entity_id": entity,
        "state": "Generic PLA",
        "last_updated": datetime.now(UTC).isoformat(),
        "attributes": {
            "friendly_name": "AMS B Tray 1",
            "empty": False,
            "color": "#2196F3FF",
            "name": "Generic PLA",
            "type": "PLA",
            "tag_uid": "fixture-tag",
            "filament_id": "fixture-bambu-filament",
            "spoolman_id": 19,
        },
        **changes,
    }


def test_snapshot_preserves_physical_order_and_does_not_treat_tray_color_as_identity(
    tmp_path,
):
    calls = []
    old = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    ordered = (
        "sensor.ams_b_tray_1",
        "sensor.ams_b_tray_2",
        "sensor.ams_a_tray_1",
        "sensor.ams_a_tray_2",
        "sensor.ams_a_tray_3",
        "sensor.ams_a_tray_4",
    )

    def respond(request):
        calls.append(request)
        assert request.method == "GET"
        assert request.url.path.startswith("/proxy/api/states/")
        assert request.headers["authorization"] == "Bearer fixture-ha-token"
        entity = request.url.path.rsplit("/", 1)[1]
        if entity == ordered[3]:
            return httpx.Response(404, text="private provider diagnostic")
        changes = {
            ordered[0]: {
                "last_updated": old,
                "last_reported": datetime.now(UTC).isoformat(),
            },
            ordered[1]: {"state": "Empty", "attributes": {"empty": True}},
            ordered[2]: {"state": "unknown"},
            ordered[4]: {"last_updated": old},
            ordered[5]: {"entity_id": "sensor.different_entity"},
        }
        return httpx.Response(200, json=tray_payload(entity, **changes[entity]))

    client, access = create_client(tmp_path / "db", respond=respond)
    with client:
        [printer, _other_printer] = save(
            client, ha_config(*ordered), ha_config("sensor.other_tray")
        )
        assert calls == []
        response = client.get(f"/api/printers/{printer['id']}/snapshot")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert all(
            value not in response.text
            for value in (
                "fixture-ha-token",
                "private provider diagnostic",
                "fixture-tag",
            )
        )
        result = response.json()
        assert result["status"] == "partial"
        slots = result["slots"]
        assert [slot["id"] for slot in slots] == list(ordered)
        assert [slot["position"] for slot in slots] == list(range(1, 7))
        assert [slot["state"] for slot in slots] == [
            "loaded",
            "empty",
            "unknown",
            "unavailable",
            "stale",
            "unknown",
        ]
        assert [call.url.path.rsplit("/", 1)[1] for call in calls] == list(ordered)
        assert all(slot["palette_values"] is None for slot in slots[1:])
        first = slots[0]
        assert first["observed_at"] != old
        assert first["name"] == "AMS B Tray 1"
        assert first["color_source"] == "Home Assistant tray color (fallback)"
        assert first["palette_values"] == {
            "hex": "#2196F3",
            "lab": None,
            "lab_provenance": None,
            "td_mm": None,
        }
        assert first["spool_id"] is None and not first["verified_loaded"]
        with pytest.raises(HTTPException, match="no verified loaded Spoolman spool"):
            access.verified_spool(printer["id"], ordered[0])


@pytest.mark.parametrize("status", [302, 401, 503])
def test_provider_failures_preserve_unavailable_slots_and_do_not_follow_redirects(
    tmp_path, status
):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            status, headers={"location": "https://other.invalid"}, text="private body"
        )

    with create_client(tmp_path / "db", respond=respond)[0] as client:
        [printer] = save(client, ha_config("sensor.tray_one", "sensor.tray_two"))
        response = client.get(f"/api/printers/{printer['id']}/snapshot")
        assert response.json()["status"] == "unavailable"
        assert [slot["state"] for slot in response.json()["slots"]] == [
            "unavailable",
            "unavailable",
        ]
        assert len(calls) == 1
        assert (
            "other.invalid" not in response.text and "private body" not in response.text
        )


def test_large_and_compressed_tray_responses_never_supply_palette_values(tmp_path):
    def respond(request):
        if request.url.path.endswith("one"):
            return httpx.Response(200, content=b" " * (65 * 1024))
        return httpx.Response(
            200,
            content=gzip.compress(b"untrusted"),
            headers={"content-encoding": "gzip"},
        )

    with create_client(tmp_path / "db", respond=respond)[0] as client:
        [printer] = save(client, ha_config("sensor.tray_one", "sensor.tray_two"))
        snapshot = client.get(f"/api/printers/{printer['id']}/snapshot").json()
        assert snapshot["status"] == "unavailable"
        assert "too large" in snapshot["slots"][0]["message"]
        assert "unsupported content encoding" in snapshot["slots"][1]["message"]
        assert all(slot["palette_values"] is None for slot in snapshot["slots"])


@pytest.mark.parametrize(
    ("snapshot_age", "slot_age", "expired"),
    [
        (15, 0, "snapshot"),
        (0, 15, "slot observation"),
    ],
)
def test_verified_slot_lookup_requires_fresh_scoped_printer_assignment(
    tmp_path, monkeypatch, snapshot_age, slot_age, expired
):
    client, access = create_client(tmp_path / "db")
    with client:
        [connection] = save(
            client,
            {
                "name": "Fixture printer",
                "provider": "middleware",
                "url": "http://middleware.invalid:5001",
            },
        )
    observed = datetime.now(UTC)
    slot = PrinterSlot(
        "T0",
        1,
        "T0",
        "loaded",
        True,
        19,
        "spoolman:fixture:spool:19",
        observed - timedelta(seconds=slot_age),
    )
    expected = {"spool_id": 19, "spool_scope_id": "spoolman:fixture:spool:19"}

    def read_spool(spool_id, *, expected_namespace):
        assert spool_id == 19 and expected_namespace == "spoolman:fixture"
        return expected

    def snapshot(_connection_id, *, include_palette):
        assert not include_palette
        return PrinterSnapshot(
            {"name": "Fixture printer", "printer_scope_id": "middleware:fixture"},
            "ready",
            "",
            observed,
            [slot],
            observed_at=observed - timedelta(seconds=snapshot_age),
        )

    monkeypatch.setattr(access, "_snapshot", snapshot)
    monkeypatch.setattr(access.inventory, "get_spool", read_spool)
    assert access.verified_spool(connection["id"], "T0") == {
        **expected,
        "printer_name": "Fixture printer",
        "slot_name": "T0",
        "printer_scope_id": "middleware:fixture",
    }

    class LaterClock:
        @staticmethod
        def now(_zone):
            return observed + timedelta(seconds=16)

    def delayed_lookup(spool_id, *, expected_namespace):
        monkeypatch.setattr(printer_api, "datetime", LaterClock)
        return read_spool(spool_id, expected_namespace=expected_namespace)

    monkeypatch.setattr(access.inventory, "get_spool", delayed_lookup)
    with pytest.raises(
        HTTPException, match=f"{expired} expired while resolving"
    ) as error:
        access.verified_spool(connection["id"], "T0")
    assert not isinstance(error.value, InlineAssignmentChanged)


def middleware_payload(**updates):
    return {
        "schema_version": 1,
        "printer": {
            "id": "klipper:0123456789abcdef",
            "name": "Klipper provider",
            "type": "klipper",
        },
        "status": "partial",
        "observed_at": datetime.now(UTC).isoformat(),
        "spoolman_namespace": "spoolman:0123456789abcdef",
        "slots": [],
        "staged": [{"kind": "afc_stage", "spool_id": 72}],
        **updates,
    }


def middleware_slot(slot_id, position, **updates):
    return {
        "id": slot_id,
        "name": slot_id,
        "position": position,
        "kind": "afc_lane",
        "state": "loaded",
        "verified_loaded": True,
        "spool_id": 42,
        "observed_at": datetime.now(UTC).isoformat(),
        "color_hex": "#234567",
        "material": "PLA",
        **updates,
    }


def test_middleware_uses_ordered_verified_assignments_and_scoped_spool_palette(
    tmp_path, monkeypatch
):
    calls = []
    catalogue_calls = []
    observed = datetime.now(UTC)
    stale = (observed - timedelta(minutes=15)).isoformat()
    payload = middleware_payload(
        slots=[
            middleware_slot("lane_z", 1),
            middleware_slot(
                "lane_a", 2, state="empty", verified_loaded=False, spool_id=None
            ),
            middleware_slot(
                "lane_later",
                4,
                state="last_known",
                verified_loaded=False,
                spool_id=42,
                observed_at=stale,
            ),
            middleware_slot("lane_stale", 5, observed_at=stale, spool_id=99),
        ]
    )

    def respond(request):
        calls.append(request)
        assert request.method == "GET" and request.url.path == "/api/printers"
        return httpx.Response(200, json=payload)

    def spool(spool_id, *, expected_namespace):
        catalogue_calls.append((spool_id, expected_namespace))
        return {
            "spool_id": spool_id,
            "spool_scope_id": f"{expected_namespace}:spool:{spool_id}",
            "color_source": "Local spool measurement",
            "palette_values": {"hex": "#112233", "td_mm": 3.6},
        }

    client, access = create_client(tmp_path / "db", respond=respond)
    monkeypatch.setattr(access.inventory, "get_spool", spool)
    with client:
        [connection] = save(
            client,
            {
                "name": "Test AFC",
                "provider": "middleware",
                "url": "http://middleware.invalid:5001",
            },
        )
        assert not calls
        fingerprint = None
        for _ in range(2):
            result = client.get(f"/api/printers/{connection['id']}/snapshot").json()
            assert result["staged"] == payload["staged"]
            assert result["printer"]["provider_printer_id"] == payload["printer"]["id"]
            if fingerprint:
                assert result["printer"]["printer_scope_id"] == fingerprint
            fingerprint = result["printer"]["printer_scope_id"]
            assert [s["position"] for s in result["slots"]] == [1, 2, 4, 5]
            assert [s["state"] for s in result["slots"]] == [
                "loaded",
                "empty",
                "last_known",
                "stale",
            ]
            assert [s["verified_loaded"] for s in result["slots"]] == [
                True,
                False,
                False,
                False,
            ]
            assert result["slots"][0]["palette_values"] == {
                "hex": "#112233",
                "td_mm": 3.6,
            }
            assert result["slots"][3]["palette_values"] is None
        expected_call = (42, payload["spoolman_namespace"])
        assert catalogue_calls == [expected_call, expected_call]
        pin = access.verified_spool(connection["id"], "lane_z")
        assert pin["printer_scope_id"] == fingerprint
        assert pin["printer_name"] == "Test AFC" and pin["slot_name"] == "lane_z"
        assert catalogue_calls[-1] == expected_call
        with pytest.raises(
            InlineAssignmentChanged, match="no verified loaded Spoolman spool"
        ):
            access.verified_spool(connection["id"], "lane_later")
        assert catalogue_calls == [expected_call, expected_call, expected_call]


def test_middleware_rejects_incompatible_responses_and_restricts_fallback_color(
    tmp_path, monkeypatch
):
    def respond(_request):
        return httpx.Response(200, json=payload)

    def unrelated_spool(_spool_id, *, expected_namespace):
        assert expected_namespace == "spoolman:0123456789abcdef"
        raise SpoolmanNamespaceMismatch()

    client, access = create_client(tmp_path / "db", respond=respond)
    monkeypatch.setattr(access.inventory, "get_spool", unrelated_spool)
    with client:
        [connection] = save(
            client,
            {
                "name": "Test AFC",
                "provider": "middleware",
                "url": "http://middleware.invalid:5001",
            },
        )
        path = f"/api/printers/{connection['id']}/snapshot"
        payload = middleware_payload(slots=[middleware_slot("lane_z", 1)])
        [slot] = client.get(path).json()["slots"]
        assert not slot["verified_loaded"] and slot["spool_scope_id"] is None
        assert slot["palette_values"]["td_mm"] is None
        assert slot["color_source"] == "Middleware slot color (fallback)"
        with pytest.raises(
            InlineAssignmentChanged, match="different Spoolman connection"
        ):
            access.verified_spool(connection["id"], "lane_z")

        for payload in (
            middleware_payload(schema_version=2),
            middleware_payload(slots=[middleware_slot("lane_z", 1, spool_id=True)]),
            middleware_payload(
                slots=[middleware_slot("lane_z", 1), middleware_slot("lane_one", 1)]
            ),
            middleware_payload(
                slots=[middleware_slot("lane_z", 2), middleware_slot("lane_one", 1)]
            ),
            middleware_payload(
                slots=[middleware_slot(f"lane_{i}", i) for i in range(1, 66)]
            ),
        ):
            result = client.get(path).json()
            assert result["status"] == "unavailable" and result["slots"] == []


def test_archived_assignment_does_not_block_review_of_later_last_known_spool(tmp_path):
    lookup_ids = []

    def spoolman_respond(request):
        assert request.method == "GET"
        spool_id = int(request.url.path.rsplit("/", 1)[1])
        lookup_ids.append(spool_id)
        return httpx.Response(
            200,
            json={
                "id": spool_id,
                "archived": spool_id == 42,
                "filament": {"id": 3, "material": "PLA", "color_hex": "AACCBB"},
            },
        )

    path = tmp_path / "db"
    spoolman = SpoolmanClient(
        "https://inventory.invalid", transport=httpx.MockTransport(spoolman_respond)
    )
    inventory = InventoryAccess(path, client=spoolman)
    expired = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    payload = middleware_payload(
        spoolman_namespace=spoolman.namespace,
        slots=[
            middleware_slot("archived", 1, spool_id=42, color_hex=None),
            middleware_slot(
                "stored",
                2,
                spool_id=43,
                color_hex=None,
                state="last_known",
                verified_loaded=False,
                observed_at=expired,
            ),
        ],
    )
    client, access = create_client(
        path,
        inventory_access=inventory,
        respond=lambda _: httpx.Response(200, json=payload),
    )
    try:
        with client:
            [connection] = save(
                client,
                {
                    "name": "Test AFC",
                    "provider": "middleware",
                    "url": "http://middleware.invalid:5001",
                },
            )
            response = client.get(f"/api/printers/{connection['id']}/snapshot")
            assert response.status_code == 200
            archived, stored = response.json()["slots"]
            assert lookup_ids == [42, 43]
            assert (
                not archived["verified_loaded"] and archived["palette_values"] is None
            )
            assert stored["state"] == "last_known" and not stored["verified_loaded"]
            assert stored["palette_values"]["hex"] == "#AACCBB"
            assert stored["spool_scope_id"] == f"{spoolman.namespace}:spool:43"
            with pytest.raises(InlineAssignmentChanged, match="archived"):
                access.verified_spool(connection["id"], "archived")
    finally:
        inventory.close()


def test_palette_lookup_does_not_publish_expired_snapshot_values(tmp_path, monkeypatch):
    now = datetime.now(UTC)
    payload = middleware_payload(
        observed_at=(now - timedelta(seconds=15)).isoformat(),
        slots=[middleware_slot("lane", 1, observed_at=now.isoformat())],
    )
    client, access = create_client(
        tmp_path / "db", respond=lambda _: httpx.Response(200, json=payload)
    )

    class LaterClock:
        @staticmethod
        def now(_zone):
            return now + timedelta(seconds=16)

    def spool(*_args, **_kwargs):
        monkeypatch.setattr(printer_middleware, "datetime", LaterClock)
        return {
            "palette_values": {"hex": "#AABBCC", "td_mm": 3},
            "color_source": "Local spool measurement",
        }

    monkeypatch.setattr(access.inventory, "get_spool", spool)
    with client:
        [connection] = save(
            client,
            {
                "name": "Test AFC",
                "provider": "middleware",
                "url": "http://middleware.invalid:5001",
            },
        )
        response = client.get(f"/api/printers/{connection['id']}/snapshot")
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot["status"] == "partial" and "stale" in snapshot["message"]
        [slot] = snapshot["slots"]
        assert slot["state"] == "stale" and not slot["verified_loaded"]
        assert slot["palette_values"] is None and slot["spool_scope_id"] is None
