from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_scanner_api import FakeScanner

from spoolsense_chroma.app import create_app
from spoolsense_chroma.inventory import SpoolmanClient
from spoolsense_chroma.measurements import (
    Measurement,
    MeasurementBundle,
    MeasurementStore,
)
from spoolsense_chroma.scanner import ScannerService, SimulatedDriver
from spoolsense_chroma.storage import ColorStore


def inventory_fixture(*, color="AACCBB", offline=False):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == "GET"
        if offline:
            raise httpx.ConnectError("private diagnostic", request=request)
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "healthy"})
        spool = {
            "id": 17,
            "filament": {
                "id": 3,
                "name": "Mint",
                "material": "PLA",
                "vendor": {"name": "Vendor"},
                "color_hex": color,
            },
            "remaining_weight": 200,
        }
        if request.url.path.endswith("/spool/17"):
            return httpx.Response(200, json=spool)
        if request.url.path.endswith("/spool"):
            return httpx.Response(200, json=[spool], headers={"x-total-count": "1"})
        return httpx.Response(404)

    return SpoolmanClient(
        "https://inventory.invalid",
        token="fixture-token",
        transport=httpx.MockTransport(respond),
    ), calls


def record(scope, scope_id, hex_color, **changes):
    return Measurement(
        scope=scope,
        scope_id=scope_id,
        hex=hex_color,
        source="manual",
        sample_type="raw_filament",
        measured_at=datetime.now(UTC),
        **changes,
    )


def save_records(path, *records):
    with ColorStore(path) as store:
        MeasurementStore(store.connection).import_bundle(
            MeasurementBundle(schema_version=1, measurements=list(records))
        )


def test_inventory_reads_do_not_create_ledger_and_keep_host_credentials_private(
    tmp_path,
):
    path = tmp_path / "db"
    inventory, calls = inventory_fixture()
    with TestClient(
        create_app(path, inventory_client=inventory), base_url="http://localhost"
    ) as client:
        status = client.get("/api/inventory/status")
        assert status.json()["auth_configured"]
        assert status.json()["available"]
        result = client.get(
            "/api/inventory/spools?q=Mint&brand=Vendor&material=PLA&limit=1&offset=0"
        )
        assert result.status_code == 200
        spool = result.json()["spools"][0]
        assert spool == client.get("/api/inventory/spools/17").json()
        assert spool["color_source"] == "Spoolman catalogue color"
        assert spool["palette_values"] == {
            "hex": "#AACCBB",
            "lab": None,
            "lab_provenance": None,
            "td_mm": None,
        }
        assert "fixture-token" not in status.text + result.text
        assert calls[-2].url.params["filament.name"] == "Mint"
        for query in ("limit=101", "offset=-1", "q=" + "a" * 121):
            assert client.get("/api/inventory/spools?" + query).status_code == 422
        assert client.get("/api/inventory/spools/0").status_code == 422
        assert client.get("/api/inventory/spools/18").status_code == 404
        assert not path.exists()


def test_offline_status_keeps_auth_configuration_without_exposing_diagnostics(tmp_path):
    inventory, _ = inventory_fixture(offline=True)
    with TestClient(
        create_app(tmp_path / "db", inventory_client=inventory),
        base_url="http://localhost",
    ) as client:
        response = client.get("/api/inventory/status")
        assert response.status_code == 200
        assert response.json()["configured"]
        assert response.json()["auth_configured"]
        assert not response.json()["available"]
        assert "private diagnostic" not in response.text
        assert "inventory.invalid" not in response.text
        assert "fixture-token" not in response.text
        assert client.get("/api/inventory/spools").status_code == 502


def test_unconfigured_and_invalid_configuration_do_not_break_demo(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("CHROMA_SPOOLMAN_URL", raising=False)
    monkeypatch.delenv("CHROMA_SPOOLMAN_TOKEN", raising=False)
    for value in (None, "https://private:secret@inventory.invalid"):
        if value:
            monkeypatch.setenv("CHROMA_SPOOLMAN_URL", value)
        with TestClient(
            create_app(tmp_path / "db"), base_url="http://localhost"
        ) as client:
            status = client.get("/api/inventory/status")
            assert not status.json()["available"]
            assert status.json()["configured"] == bool(value)
            assert "secret" not in status.text
            assert client.get("/api/demo").status_code == 200


def test_public_mode_never_touches_host_inventory(tmp_path):
    inventory, calls = inventory_fixture()
    try:
        with TestClient(
            create_app(tmp_path / "db", public=True, inventory_client=inventory),
            base_url="http://localhost",
        ) as client:
            assert not client.get("/api/config").json()["inventory_available"]
            for route in ("status", "spools", "spools/17"):
                assert client.get("/api/inventory/" + route).status_code == 403
            assert (
                client.post(
                    "/api/scanner/captures",
                    json={
                        "device_id": "test-device",
                        "inventory_spool_id": 17,
                        "inventory_scope_id": "spoolman:fixture:spool:17",
                    },
                ).status_code
                == 403
            )
        assert calls == []
    finally:
        inventory.close()


def test_local_measurement_precedence_never_inherits_td_or_changes_catalogue(tmp_path):
    path = tmp_path / "db"
    inventory, _ = inventory_fixture()
    spool = inventory.get_spool(17)
    shared = record("filament", spool["filament_scope_id"], "#111111", td_mm=4.0)
    save_records(path, shared)
    with TestClient(
        create_app(path, inventory_client=inventory), base_url="http://localhost"
    ) as client:
        response = client.get("/api/inventory/spools/17").json()
        assert response["color_source"] == "Local shared filament measurement"
        assert response["palette_values"]["td_mm"] == 4.0
        specific = record("spool", spool["spool_scope_id"], "#222222", td_mm=None)
        save_records(path, specific)
        response = client.get("/api/inventory/spools/17").json()
        assert response["color_source"] == "Local spool measurement"
        assert response["local_measurement_id"] == str(specific.id)
        assert response["palette_values"]["hex"] == "#222222"
        assert response["palette_values"]["td_mm"] is None
        assert response["catalog_hex"] == "#AACCBB"
        assert client.get("/api/inventory/spools").json()["spools"] == [response]
        save_records(
            path,
            record("spool", spool["spool_scope_id"], "#333333", stability="unstable"),
            specific.model_copy(
                update={
                    "id": uuid4(),
                    "sample_type": "printed_sample",
                    "hex": "#444444",
                }
            ),
            record("spool", "simulated:" + spool["spool_scope_id"], "#555555"),
        )
        assert client.get("/api/inventory/spools/17").json() == response
        with ColorStore(path) as store:
            assert store.entries() == []


def test_missing_catalogue_color_can_be_measured_without_fabricated_palette(tmp_path):
    inventory, _ = inventory_fixture(color=None)
    with TestClient(
        create_app(tmp_path / "db", inventory_client=inventory),
        base_url="http://localhost",
    ) as client:
        spool = client.get("/api/inventory/spools/17").json()
        assert spool["palette_values"] is None
        assert spool["catalog_hex"] is None
        assert spool["warnings"]


@pytest.mark.parametrize("simulated", [False, True])
def test_inventory_capture_pins_identity_and_only_saves_approved_local_measurement(
    tmp_path, simulated
):
    path = tmp_path / "db"
    inventory, calls = inventory_fixture()
    scanner = FakeScanner(simulated=simulated)
    with TestClient(
        create_app(path, inventory_client=inventory, scanner_service=scanner),
        base_url="http://localhost",
    ) as client:
        response = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "test-device",
                "inventory_spool_id": 17,
                "inventory_scope_id": inventory.get_spool(17)["spool_scope_id"],
            },
        )
        assert response.status_code == 202, response.text
        job = response.json()
        assert calls[-1].url.path == "/api/v1/spool/17"
        assert job["inventory_spool"]["filament_id"] == 3
        assert job["scope_id"].startswith(
            "simulated:spoolman:" if simulated else "spoolman:"
        )
        url = f"/api/scanner/captures/{job['id']}"
        auth = {"X-Chroma-Scanner-Token": job["token"]}
        assert client.post(url + "/save", headers=auth).status_code == 409
        scanner.finish(job["id"])
        assert not path.exists()
        saved = client.post(
            url + "/save", headers=auth, json={"inventory_spool_id": 99}
        ).json()
        assert saved["measurement"]["external_spool_id"] == "17"
        assert saved["measurement"]["external_filament_id"] == "3"
        assert saved["measurement"]["scope_id"] == job["scope_id"]
        fresh = client.get("/api/inventory/spools/17").json()
        assert fresh["palette_values"]["hex"] == ("#AACCBB" if simulated else "#123456")
        with ColorStore(path) as store:
            assert (
                len(MeasurementStore(store.connection).export_bundle().measurements)
                == 1
            )
            assert store.entries() == []
        assert all(call.method == "GET" for call in calls)


@pytest.mark.parametrize("offline", [False, True])
def test_failed_inventory_lookup_never_opens_scanner(tmp_path, offline):
    inventory, _ = inventory_fixture(offline=offline)
    scanner = FakeScanner()
    with TestClient(
        create_app(
            tmp_path / "db", inventory_client=inventory, scanner_service=scanner
        ),
        base_url="http://localhost",
    ) as client:
        response = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "test-device",
                "inventory_spool_id": 99,
                "inventory_scope_id": "spoolman:fixture:spool:99",
            },
        )
        assert response.status_code == (502 if offline else 404)
        for identity in (
            {},
            {"scope_id": "local:one", "inventory_spool_id": 17},
            {"inventory_spool_id": "17"},
        ):
            assert (
                client.post(
                    "/api/scanner/captures",
                    json={"device_id": "test-device", **identity},
                ).status_code
                == 422
            )
        assert scanner.jobs == {}
        assert not (tmp_path / "db").exists()


def test_actual_simulator_capture_with_inventory_binding(tmp_path):
    inventory, _ = inventory_fixture()
    with TestClient(
        create_app(
            tmp_path / "db",
            inventory_client=inventory,
            scanner_service=ScannerService(SimulatedDriver(interval_s=0)),
        ),
        base_url="http://localhost",
    ) as client:
        assert client.get("/api/scanner").json()["devices"]
        response = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "simulated-td1s",
                "inventory_spool_id": 17,
                "inventory_scope_id": inventory.get_spool(17)["spool_scope_id"],
            },
        )
        assert response.status_code == 202, response.text
        job = response.json()
        url = f"/api/scanner/captures/{job['id']}"
        auth = {"X-Chroma-Scanner-Token": job["token"]}
        deadline = monotonic() + 3
        while job["state"] == "running" and monotonic() < deadline:
            sleep(0.01)
            job = client.get(url, headers=auth).json()
        assert job["state"] == "complete"
        saved = client.post(url + "/save", headers=auth)
        assert saved.status_code == 200, saved.text
        assert saved.json()["measurement"]["external_spool_id"] == "17"
        assert saved.json()["measurement"]["source"] == "simulated-td1s"


def test_stale_inventory_identity_and_manual_reserved_scope_never_open_scanner(
    tmp_path,
):
    inventory, calls = inventory_fixture()
    scanner = FakeScanner()
    with TestClient(
        create_app(
            tmp_path / "db", inventory_client=inventory, scanner_service=scanner
        ),
        base_url="http://localhost",
    ) as client:
        stale = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "test-device",
                "inventory_spool_id": 17,
                "inventory_scope_id": "spoolman:previous:spool:17",
            },
        )
        assert stale.status_code == 409
        assert len(calls) == 1
        for identity in (
            {"scope_id": "spoolman:previous:spool:17"},
            {"inventory_spool_id": 17},
            {
                "scope_id": "local:one",
                "inventory_scope_id": "spoolman:previous:spool:17",
            },
        ):
            assert (
                client.post(
                    "/api/scanner/captures",
                    json={
                        "device_id": "test-device",
                        **identity,
                    },
                ).status_code
                == 422
            )
        assert scanner.jobs == {}
        assert not (tmp_path / "db").exists()


def test_approved_capture_stays_local_and_idempotent_when_inventory_goes_offline(
    tmp_path, monkeypatch
):
    inventory, calls = inventory_fixture()
    scanner = FakeScanner()
    with TestClient(
        create_app(
            tmp_path / "db", inventory_client=inventory, scanner_service=scanner
        ),
        base_url="http://localhost",
    ) as client:
        spool = client.get("/api/inventory/spools/17").json()
        job = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "test-device",
                "inventory_spool_id": 17,
                "inventory_scope_id": spool["spool_scope_id"],
            },
        ).json()
        scanner.finish(job["id"])
        call_count = len(calls)

        def cannot_contact_inventory(*args, **kwargs):
            raise AssertionError("Approval must not depend on an inventory request")

        monkeypatch.setattr(inventory, "get_spool", cannot_contact_inventory)
        monkeypatch.setattr(inventory, "search", cannot_contact_inventory)
        url = f"/api/scanner/captures/{job['id']}/save"
        auth = {"X-Chroma-Scanner-Token": job["token"]}
        first = client.post(url, headers=auth)
        assert first.status_code == 200, first.text
        assert client.post(url, headers=auth).json() == first.json()
        assert len(calls) == call_count
        with ColorStore(tmp_path / "db") as store:
            records = MeasurementStore(store.connection).export_bundle().measurements
            assert len(records) == 1
            assert records[0].scope_id == spool["spool_scope_id"]
