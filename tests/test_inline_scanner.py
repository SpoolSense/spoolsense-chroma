from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_printer_api import create_client, middleware_payload, middleware_slot, save
from test_scanner_api import FakeScanner

from spoolsense_chroma.measurements import MeasurementStore
from spoolsense_chroma.scanner_api import scanner_router
from spoolsense_chroma.storage import ColorStore

CONNECTION = "abcd" * 8
MAPPING = {"connection_id": CONNECTION, "slot_id": "tool-1", "device_id": "test-device"}
SETTINGS = {"mappings": [MAPPING]}


class Printers:
    def __init__(self):
        self.state = "loaded"
        self.spool_id = 17
        self.filament_id = 3
        self.printer_scope_id = "printer:fixture"
        self.calls = []

    def snapshot(self, connection_id):
        self.calls.append(("snapshot", connection_id))
        if connection_id != CONNECTION:
            raise HTTPException(404, "Unknown printer")
        return SimpleNamespace(
            status="ready",
            message="",
            slots=[SimpleNamespace(id="tool-1"), SimpleNamespace(id="tool-2")],
        )

    def verified_spool(self, connection_id, slot_id):
        self.calls.append(("verified_spool", connection_id, slot_id))
        if self.state == "disconnected":
            raise HTTPException(503, "Printer unavailable")
        if self.state != "loaded":
            raise HTTPException(409, "No verified loaded spool")
        return {
            "spool_id": self.spool_id,
            "filament_id": self.filament_id,
            "spool_scope_id": f"spoolman:0123456789abcdef:spool:{self.spool_id}",
            "name": "Fixture spool",
            "material": "PLA",
            "manufacturer": None,
            "slot_name": "Tool 1",
            "printer_name": "Fixture printer",
            "printer_scope_id": self.printer_scope_id,
        }


def api(path, scanner, printers, public=False):
    app = FastAPI()
    app.include_router(
        scanner_router(path, public=public, service=scanner, printers=printers)
    )
    return TestClient(app)


def capture(client):
    return client.post(
        "/api/scanner/captures", json={"device_id": "test-device", "inline": True}
    )


def setup(client, scanner):
    assert client.post("/api/scanner/settings", json=SETTINGS).status_code == 200
    response = capture(client)
    assert response.status_code == 202, response.text
    state = response.json()
    scanner.finish(state["id"])
    return (
        state,
        f"/api/scanner/captures/{state['id']}",
        {"x-chroma-scanner-token": state["token"]},
    )


@pytest.mark.parametrize("simulated", [False, True])
def test_mapping_persistence_capture_provenance_and_idempotent_approval(
    tmp_path, simulated
):
    path = tmp_path / "ledger"
    scanner = FakeScanner(simulated=simulated)
    printers = Printers()
    with api(path, scanner, printers) as client:
        state, url, auth = setup(client, scanner)
        assert state["inline_binding"] == {
            **MAPPING,
            "slot_name": "Tool 1",
            "printer_name": "Fixture printer",
            "printer_scope_id": "printer:fixture",
        }
        assert state["inventory_spool"]["spool_id"] == 17
        assert (
            client.post(
                url + "/save", headers={"x-chroma-scanner-token": "wrong"}
            ).status_code
            == 404
        )
        approved = client.post(url + "/save", headers=auth)
        assert approved.status_code == 200, approved.text
        record = approved.json()["measurement"]
        assert record["raw_data"]["inline_binding"] == state["inline_binding"]
        assert (
            record["scope_id"]
            == ("simulated:" if simulated else "")
            + "spoolman:0123456789abcdef:spool:17"
        )
        assert (
            record["external_spool_id"] == "17"
            and record["external_filament_id"] == "3"
        )
        assert printers.calls == [
            ("snapshot", CONNECTION),
            ("verified_spool", CONNECTION, "tool-1"),
            ("verified_spool", CONNECTION, "tool-1"),
        ]
        printers.state = "disconnected"
        assert client.post(url + "/save", headers=auth).json() == approved.json()
    with api(path, scanner, printers) as client:
        assert client.get("/api/scanner/settings").json() == SETTINGS
    with ColorStore(path) as store:
        assert len(MeasurementStore(store.connection).export_bundle().measurements) == 1
    assert (tmp_path / "ledger.inline-settings.json").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    "change", ["spool", "printer", "filament", "mapping", "staged", "disconnected"]
)
def test_changed_inline_identity_cannot_relabel_complete_capture(tmp_path, change):
    path = tmp_path / "ledger"
    scanner, printers = FakeScanner(), Printers()
    with api(path, scanner, printers) as client:
        state, url, auth = setup(client, scanner)
        if change == "spool":
            printers.spool_id += 1
        elif change == "printer":
            printers.printer_scope_id = "printer:replacement"
        elif change == "filament":
            printers.filament_id += 1
        elif change == "mapping":
            assert (
                client.post("/api/scanner/settings", json={"mappings": []}).status_code
                == 200
            )
            assert (
                client.post("/api/scanner/settings", json=SETTINGS).status_code == 200
            )
        else:
            printers.state = change
        rejected = client.post(url + "/save", headers=auth)
        assert rejected.status_code == (503 if change == "disconnected" else 409)
        assert not path.exists()
        status = client.get(url, headers=auth).json()
        assert status["result"]["hex"] == "#123456"
        assert status["inventory_spool"] == state["inventory_spool"]
        if change in ("spool", "printer", "filament", "mapping"):
            printers.spool_id, printers.filament_id, printers.printer_scope_id = (
                17,
                3,
                "printer:fixture",
            )
            assert client.post(url + "/save", headers=auth).status_code == 409


def test_invalid_and_unverified_mappings_block_capture(tmp_path):
    path = tmp_path / "db"
    scanner, printers = FakeScanner(), Printers()
    with api(path, scanner, printers) as client:
        assert client.get("/api/scanner/settings").json() == {"mappings": []}
        assert capture(client).status_code == 409
        for changes, code in [
            ({"device_id": "disconnected"}, 409),
            ({"slot_id": "unknown"}, 409),
            ({"connection_id": "a" * 32}, 404),
            ({"slot_id": " "}, 422),
        ]:
            assert (
                client.post(
                    "/api/scanner/settings", json={"mappings": [{**MAPPING, **changes}]}
                ).status_code
                == code
            )
        assert (
            client.post(
                "/api/scanner/settings", json={"mappings": [MAPPING, MAPPING]}
            ).status_code
            == 422
        )
        assert client.get("/api/scanner/settings").json() == {"mappings": []}
        assert not list(tmp_path.iterdir())
        assert client.post("/api/scanner/settings", json=SETTINGS).status_code == 200
        printers.state = "staged"
        assert capture(client).status_code == 409
        assert not scanner.jobs
        printers.state = "loaded"
        assert capture(client).status_code == 202
        assert (
            client.post(
                "/api/scanner/captures",
                json={
                    "device_id": "test-device",
                    "inline": True,
                    "scope_id": "desk:spool",
                },
            ).status_code
            == 422
        )


def test_public_inline_settings_and_capture_do_no_io(tmp_path):
    printers = Printers()
    with api(tmp_path / "db", FakeScanner(), printers, public=True) as client:
        assert client.get("/api/scanner/settings").status_code == 403
        assert client.post("/api/scanner/settings", json=SETTINGS).status_code == 403
        assert capture(client).status_code == 403
        assert printers.calls == []
        assert not list(tmp_path.iterdir())


def test_inline_settings_replace_and_cleanup_failure_preserves_previous_mapping(
    tmp_path, monkeypatch
):
    path = tmp_path / "db"
    with api(path, FakeScanner(), Printers()) as client:
        assert client.post("/api/scanner/settings", json=SETTINGS).status_code == 200

        def denied(*args, **kwargs):
            raise PermissionError("Fixture directory is read-only")

        with monkeypatch.context() as patch:
            patch.setattr("spoolsense_chroma.inline_settings.os.replace", denied)
            patch.setattr(Path, "unlink", denied)
            result = client.post("/api/scanner/settings", json={"mappings": []})
        assert result.status_code == 503
        assert "Could not save inline device mappings" in result.json()["detail"]
        assert client.get("/api/scanner/settings").json() == SETTINGS


@pytest.mark.parametrize("interruption", ["empty", "unavailable"])
def test_inline_approval_after_slot_recovery(tmp_path, monkeypatch, interruption):
    path = tmp_path / "db"
    current = "loaded"

    def respond(request):
        assert request.method == "GET"
        slot = middleware_slot("tool-1", 1)
        if current == "empty":
            slot.update(state="empty", verified_loaded=False, spool_id=None)
        elif current == "unavailable":
            return httpx.Response(503)
        return httpx.Response(200, json=middleware_payload(slots=[slot]))

    def spool(spool_id, *, expected_namespace):
        return {
            "spool_id": spool_id,
            "filament_id": 3,
            "spool_scope_id": f"{expected_namespace}:spool:{spool_id}",
        }

    printer_client, printers = create_client(path, respond=respond)
    monkeypatch.setattr(printers.inventory, "get_spool", spool)
    scanner = FakeScanner()
    with printer_client, api(path, scanner, printers) as client:
        [connection] = save(
            printer_client,
            {
                "name": "Test printer",
                "provider": "middleware",
                "url": "http://middleware.invalid",
            },
        )
        settings = {"mappings": [{**MAPPING, "connection_id": connection["id"]}]}
        assert client.post("/api/scanner/settings", json=settings).status_code == 200
        started = capture(client)
        assert started.status_code == 202, started.text
        state = started.json()
        scanner.finish(state["id"])
        url = f"/api/scanner/captures/{state['id']}/save"
        auth = {"x-chroma-scanner-token": state["token"]}
        current = interruption
        assert client.post(url, headers=auth).status_code == 409
        current = "loaded"
        retried = client.post(url, headers=auth)
        if interruption == "unavailable":
            assert retried.status_code == 200, retried.text
        else:
            assert retried.status_code == 409
            assert "capture again" in retried.json()["detail"]
            assert not path.exists()
            fresh = capture(client).json()
            scanner.finish(fresh["id"])
            approved = client.post(
                f"/api/scanner/captures/{fresh['id']}/save",
                headers={"x-chroma-scanner-token": fresh["token"]},
            )
            assert approved.status_code == 200, approved.text


@pytest.mark.parametrize("operation", ["start", "save", "settings"])
def test_slow_printer_requests_do_not_block_capture_status_or_cancel(tmp_path, operation):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    scanner, printers = FakeScanner(), Printers()
    entered, release = Event(), Event()
    with api(tmp_path / "db", scanner, printers) as client:
        _state, url, auth = setup(client, scanner)
        method = "snapshot" if operation == "settings" else "verified_spool"
        original = getattr(printers, method)

        def slow(*args):
            entered.set()
            assert release.wait(5)
            return original(*args)

        setattr(printers, method, slow)
        with ThreadPoolExecutor(3) as pool:
            if operation == "start":
                pending = pool.submit(capture, client)
            elif operation == "save":
                pending = pool.submit(client.post, url + "/save", headers=auth)
            else:
                pending = pool.submit(client.post, "/api/scanner/settings", json={
                    "mappings": [{**MAPPING, "slot_id": "tool-2"}],
                })
            try:
                assert entered.wait(2)
                status = pool.submit(client.get, url, headers=auth).result(timeout=2)
                assert status.status_code == 200
                cancelled = pool.submit(client.post, url + "/cancel", headers=auth).result(timeout=2)
                assert cancelled.status_code == 200
                # A mapping change while the network request is pending must win.
                assert client.post("/api/scanner/settings", json={"mappings": []}).status_code == 200
            finally:
                release.set()
            assert pending.result(timeout=3).status_code == 409
