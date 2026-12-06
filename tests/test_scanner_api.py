from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.measurements import MeasurementStore
from spoolsense_chroma.scanner import ScannerBusy, ScannerNotFound, ScannerUnavailable
from spoolsense_chroma.storage import ColorStore


class FakeScanner:
    def __init__(self, *, simulated=False, available=True):
        self.simulated = simulated
        self.available = available
        self.jobs = {}
        self.owners = {}
        self.closed = False

    def discover(self):
        if not self.available:
            raise ScannerUnavailable("Install the scanner extra")
        return [
            {"id": "test-device", "label": "Test scanner", "simulated": self.simulated}
        ]

    def start_capture(self, device_id, *, owner):
        if device_id != "test-device":
            raise ScannerNotFound("Unknown device")
        if any(j["state"] == "running" for j in self.jobs.values()):
            raise ScannerBusy("Scanner is already measuring")
        identifier = str(uuid4())
        job = {
            "id": identifier,
            "device_id": device_id,
            "simulated": self.simulated,
            "state": "running",
            "sample_count": 0,
            "target_count": 3,
            "message": "Measuring",
            "result": None,
        }
        self.jobs[identifier] = job
        self.owners[identifier] = owner
        return dict(job)

    def capture_status(self, identifier, *, owner):
        if self.owners.get(identifier) != owner:
            raise ScannerNotFound("Not found")
        return dict(self.jobs[identifier])

    def finish(self, identifier, stability="stable"):
        self.jobs[identifier].update(
            state="complete",
            sample_count=3,
            result={
                "hex": "#123456",
                "td_mm": 2.4,
                "measured_at": datetime.now(UTC).isoformat(),
                "sample_count": 3,
                "stability": stability,
                "source": "simulated-td1s" if self.simulated else "td1s",
                "device": "Test scanner",
                "raw_data": {"simulated": self.simulated},
                "sample_type": "raw_filament",
            },
        )

    def cancel(self, identifier, *, owner):
        self.capture_status(identifier, owner=owner)
        if self.jobs[identifier]["state"] == "running":
            self.jobs[identifier].update(state="cancelled", result=None)
        return dict(self.jobs[identifier])

    def close(self):
        self.closed = True


def start(client, scope="local:spool-a"):
    result = client.post(
        "/api/scanner/captures", json={"device_id": "test-device", "scope_id": scope}
    )
    assert result.status_code == 202, result.text
    body = result.json()
    return body, {"X-Chroma-Scanner-Token": body["token"]}


@pytest.mark.parametrize("simulated", [False, True])
def test_capture_needs_approval_and_keeps_spool_identity_and_provenance(
    tmp_path, simulated
):
    path = tmp_path / "colors.sqlite3"
    scanner = FakeScanner(simulated=simulated)
    with TestClient(
        create_app(path, scanner_service=scanner), base_url="http://localhost"
    ) as client:
        assert client.get("/api/config").json()["scanner_available"]
        assert client.get("/api/scanner").json()["simulated"] == simulated
        job, auth = start(client)
        url = f"/api/scanner/captures/{job['id']}"
        assert client.post(url + "/save", headers=auth).status_code == 409
        scanner.finish(job["id"])
        preview = client.get(url, headers=auth).json()
        assert preview["result"]["lab_provenance"] == "derived"
        assert "token" not in preview
        assert not path.exists()
        # Save cannot change the identity pinned when capture started.
        saved = client.post(
            url + "/save", headers=auth, json={"scope_id": "local:other"}
        )
        assert saved.status_code == 200, saved.text
        scope = "simulated:local:spool-a" if simulated else "local:spool-a"
        assert saved.json()["measurement"]["scope_id"] == scope
        assert saved.json()["palette_values"]["lab_provenance"] == "derived"
        assert saved.json()["palette_values"]["td_mm"] == 2.4
        assert client.post(url + "/save", headers=auth).json() == saved.json()
        with ColorStore(path) as store:
            ledger = MeasurementStore(store.connection)
            assert len(ledger.export_bundle().measurements) == 1
            assert (
                str(ledger.resolve(spool_id=scope).id)
                == saved.json()["measurement"]["id"]
            )
            if simulated:
                assert ledger.resolve(spool_id="local:spool-a") is None
            assert store.entries() == []
    assert scanner.closed


def test_capture_owner_and_concurrent_clients(tmp_path):
    scanner = FakeScanner()
    with TestClient(
        create_app(tmp_path / "db", scanner_service=scanner),
        base_url="http://localhost",
    ) as client:
        job, auth = start(client)
        url = f"/api/scanner/captures/{job['id']}"
        assert (
            client.post(
                "/api/scanner/captures",
                json={"device_id": "test-device", "scope_id": "local:other"},
            ).status_code
            == 409
        )
        for headers in (
            {},
            {"X-Chroma-Scanner-Token": "wrong"},
            {b"X-Chroma-Scanner-Token": b"\xff"},
        ):
            assert client.get(url, headers=headers).status_code == 404
            assert client.post(url + "/cancel", headers=headers).status_code == 404
            assert client.post(url + "/save", headers=headers).status_code == 404
        assert client.post(url + "/cancel", headers=auth).json()["state"] == "cancelled"
        assert client.post(url + "/save", headers=auth).status_code == 409
        second, second_auth = start(client, "local:other")
        assert (
            client.get(
                f"/api/scanner/captures/{second['id']}", headers=auth
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/scanner/captures/{second['id']}", headers=second_auth
            ).status_code
            == 200
        )


def test_unstable_samples_and_unknown_devices_never_save(tmp_path):
    path = tmp_path / "db"
    scanner = FakeScanner()
    with TestClient(
        create_app(path, scanner_service=scanner), base_url="http://localhost"
    ) as client:
        assert (
            client.post(
                "/api/scanner/captures",
                json={"device_id": "/arbitrary/path", "scope_id": "local:a"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/scanner/captures",
                json={"device_id": "test-device", "scope_id": "a"},
            ).status_code
            == 422
        )
        job, auth = start(client)
        scanner.finish(job["id"], stability="unstable")
        assert (
            client.post(
                f"/api/scanner/captures/{job['id']}/save", headers=auth
            ).status_code
            == 409
        )
        assert not path.exists()


def test_missing_dependency_is_actionable_and_public_mode_blocks_scanner(tmp_path):
    path = tmp_path / "db"
    with TestClient(
        create_app(path, scanner_service=FakeScanner(available=False)),
        base_url="http://localhost",
    ) as client:
        body = client.get("/api/scanner").json()
        assert not body["available"]
        assert "Install" in body["message"]
        assert client.get("/api/demo").status_code == 200
    with TestClient(
        create_app(path, public=True, scanner_service=FakeScanner())
    ) as client:
        assert not client.get("/api/config").json()["scanner_available"]
        assert client.get("/api/scanner").status_code == 403
        assert (
            client.post(
                "/api/scanner/captures",
                json={"device_id": "test-device", "scope_id": "local:a"},
            ).status_code
            == 403
        )
        assert client.get("/api/scanner/captures/unknown").status_code == 403
        assert client.post("/api/scanner/captures/unknown/save").status_code == 403
        assert client.post("/api/scanner/captures/unknown/cancel").status_code == 403
        assert not path.exists()
