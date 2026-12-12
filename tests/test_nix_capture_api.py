import copy
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma import nix_api
from spoolsense_chroma.app import create_app

DEVICE = "0123456789abcdef01234567"
# Synthetic session bytes, unrelated to any physical device.
SESSION = bytes([0xF0]) + bytes(20)
RESULT = {
    "captured_at": "2026-01-01T12:00:00+00:00",
    "firmware": "F0.0.0",
    "mode": "M2",
    "device_status": 1,
    "colors": {
        ref: {
            "illuminant": ref,
            "observer_degrees": 2,
            "mode": "M2",
            "hex": "#808080",
            "lab": [53.123456, 0.1, -0.2],
        }
        for ref in ("D50", "D65")
    },
}


@pytest.fixture
def capture_client(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    session = tmp_path / "private-session.bin"
    session.write_bytes(SESSION)
    monkeypatch.setenv("CHROMA_NIX_SESSION_FILE", str(session))
    capture = Mock(side_effect=lambda *a, **kw: copy.deepcopy(RESULT))
    monkeypatch.setattr(nix_api, "capture_mini3", capture)
    with TestClient(
        create_app(tmp_path / "colors.sqlite3", public=False),
        base_url="http://localhost",
    ) as client:
        yield client, capture, session


def scan(client):
    response = client.post(
        "/api/nix/captures", json={"device_id": DEVICE, "label": "  Printed green  "}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def approve(client, result, action="save"):
    return client.post(
        f"/api/nix/captures/{result['capture_id']}/{action}",
        headers={"X-Chroma-Nix-Token": result["capture_token"]},
    )


def test_filament_sample_is_saved_for_local_spool_without_inventing_td(capture_client):
    client, capture, _ = capture_client
    response = client.post("/api/nix/captures", json={
        "device_id": DEVICE, "label": "Sidewall", "spool_label": "  Example spool  ",
    })
    assert response.status_code == 200
    result = response.json()
    assert result["measurement"]["scope"] == "spool"
    assert result["measurement"]["scope_id"] == "local:Example spool"
    assert client.get("/api/saved-measurements").json()["entries"] == []
    assert approve(client, result).status_code == 200
    entry = client.get("/api/saved-measurements").json()["entries"][0]
    assert entry["label"] == "Example spool"
    assert entry["sample_type"] == "printed_sample"
    assert entry["td1s_device_values"] is False
    assert entry["palette_values"]["td_mm"] is None
    assert entry["palette_values"]["lab"] == RESULT["colors"]["D65"]["lab"]
    capture.assert_called_once()


@pytest.mark.parametrize("label", ["", "  ", "bad\nlabel", "a" * 121])
def test_invalid_spool_label_never_opens_nix(capture_client, label):
    client, capture, _ = capture_client
    assert client.post("/api/nix/captures", json={
        "device_id": DEVICE, "label": "Sidewall", "spool_label": label,
    }).status_code == 422
    capture.assert_not_called()


def test_capture_requires_explicit_save_and_preserves_measured_lab(capture_client):
    client, capture, _ = capture_client
    result = scan(client)
    capture.assert_called_once_with(SESSION, device_id=DEVICE)
    record = result["measurement"]
    assert record["lab"] == RESULT["colors"]["D65"]["lab"]
    assert record["lab_provenance"] == "measured"
    assert record["sample_type"] == "printed_sample"
    assert record["sample_count"] == 1 and record["stability"] == "unknown"
    assert record["td_mm"] is None
    assert record["scope_id"] == "local-sample:Printed green"
    assert record["raw_data"]["colors"] == RESULT["colors"]
    assert client.get("/api/nix/measurements").json()["measurements"] == []
    for _ in range(2):
        assert approve(client, result).json()["saved"] is True
    saved = client.get("/api/nix/measurements").json()
    assert saved == {"schema_version": 1, "measurements": [record]}
    assert "capture_token" not in str(saved)
    assert approve(client, result, "discard").status_code == 200
    assert client.get("/api/nix/measurements").json() == saved


def test_capture_ownership_discard_and_expiry(capture_client, monkeypatch):
    client, _, _ = capture_client
    clock = [0.0]
    monkeypatch.setattr(nix_api, "monotonic", lambda: clock[0])
    first, second = scan(client), scan(client)
    wrong = {**first, "capture_token": second["capture_token"]}
    for action in ("save", "discard"):
        assert approve(client, wrong, action).status_code == 404
    assert approve(client, first, "discard").status_code == 200
    assert approve(client, first).status_code == 404
    clock[0] = 601.0
    assert approve(client, second).status_code == 404
    assert client.get("/api/nix/measurements").json()["measurements"] == []


def test_failed_save_retains_capture_for_retry(capture_client, monkeypatch):
    client, _, _ = capture_client
    result = scan(client)
    original = nix_api.MeasurementStore.import_bundle
    with monkeypatch.context() as context:
        context.setattr(
            nix_api.MeasurementStore,
            "import_bundle",
            Mock(side_effect=sqlite3.OperationalError("private database path")),
        )
        response = approve(client, result)
    assert response.status_code == 503
    assert "private database path" not in response.text
    assert "retry" in response.text
    assert nix_api.MeasurementStore.import_bundle is original
    assert approve(client, result).json()["saved"] is True
    assert len(client.get("/api/nix/measurements").json()["measurements"]) == 1


@pytest.mark.parametrize("packet", [b"", b"wrong", SESSION + b"extra"])
def test_invalid_session_never_opens_device(capture_client, packet):
    client, capture, session = capture_client
    session.write_bytes(packet)
    response = client.post(
        "/api/nix/captures", json={"device_id": DEVICE, "label": "Sample"}
    )
    assert response.status_code == 503
    assert str(session) not in response.text
    capture.assert_not_called()


@pytest.mark.parametrize("label", ["", "   ", "bad\nlabel", "x" * 121])
def test_invalid_label_never_opens_device(capture_client, label):
    client, capture, _ = capture_client
    assert (
        client.post(
            "/api/nix/captures", json={"device_id": DEVICE, "label": label}
        ).status_code
        == 422
    )
    capture.assert_not_called()


def test_bad_color_reference_cannot_be_saved(capture_client):
    client, capture, _ = capture_client
    invalid = copy.deepcopy(RESULT)
    invalid["colors"]["D65"]["illuminant"] = "D50"
    capture.side_effect = None
    capture.return_value = invalid
    response = client.post(
        "/api/nix/captures", json={"device_id": DEVICE, "label": "Sample"}
    )
    assert response.status_code == 502
    assert client.get("/api/nix/measurements").json()["measurements"] == []


def test_capacity_released_when_capture_discarded(capture_client):
    client, capture, _ = capture_client
    results = [scan(client) for _ in range(16)]
    response = client.post(
        "/api/nix/captures", json={"device_id": DEVICE, "label": "Sample"}
    )
    assert response.status_code == 409
    assert capture.call_count == 16
    approve(client, results[0], "discard")
    scan(client)
    assert capture.call_count == 17


def test_cross_origin_capture_never_opens_device(capture_client):
    client, capture, _ = capture_client
    response = client.post(
        "/api/nix/captures",
        json={"device_id": DEVICE, "label": "Sample"},
        headers={"Origin": "https://untrusted.example"},
    )
    assert response.status_code == 403
    capture.assert_not_called()


def test_saved_capture_capacity_requires_discard_and_preserves_ledger(capture_client):
    client, capture, _ = capture_client
    results = [scan(client) for _ in range(16)]
    assert approve(client, results[0]).status_code == 200
    response = client.post(
        "/api/nix/captures", json={"device_id": DEVICE, "label": "Sample"}
    )
    assert response.status_code == 409
    assert "Discard a capture" in response.json()["detail"]
    assert capture.call_count == 16
    assert approve(client, results[0], "discard").status_code == 200
    scan(client)
    assert capture.call_count == 17
    assert len(client.get("/api/nix/measurements").json()["measurements"]) == 1


def test_public_routes_never_touch_device_or_ledger(tmp_path, monkeypatch):
    capture = Mock(side_effect=AssertionError("Must not capture"))
    store = Mock(side_effect=AssertionError("Must not access measurements"))
    monkeypatch.setattr(nix_api, "capture_mini3", capture)
    monkeypatch.setattr(nix_api, "ColorStore", store)
    with TestClient(create_app(tmp_path / "public.sqlite3", public=True)) as client:
        for method, path, options in [
            ("GET", "devices", {}),
            ("GET", "measurements", {}),
            ("POST", "captures", {"json": {"device_id": DEVICE, "label": "Sample"}}),
            ("POST", "captures/example/save", {}),
            ("POST", "captures/example/discard", {}),
        ]:
            assert (
                client.request(method, f"/api/nix/{path}", **options).status_code == 403
            )
    capture.assert_not_called()
    store.assert_not_called()


def test_fresh_install_capture_uses_package_without_local_setup(tmp_path, monkeypatch):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    capture = Mock(return_value=copy.deepcopy(RESULT))
    monkeypatch.setattr(nix_api, "capture_mini3", capture)
    with TestClient(
        create_app(tmp_path / "colors.sqlite3", public=False),
        base_url="http://localhost",
    ) as client:
        scan(client)
    packet = capture.call_args.args[0]
    assert len(packet) == 21 and packet[0] == 0xF0
    assert not (tmp_path / "nix-session.bin").exists()


def test_inaccessible_legacy_setup_is_reported_without_opening_usb(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    capture = Mock()
    monkeypatch.setattr(nix_api, "capture_mini3", capture)
    monkeypatch.setattr(nix_api, "nix_usb_status", lambda: {"devices": []})
    original = Path.exists

    def denied(path):
        if path.name == "nix-session.bin":
            raise PermissionError("private directory")
        return original(path)

    monkeypatch.setattr(Path, "exists", denied)
    with TestClient(
        create_app(tmp_path / "colors.sqlite3"), base_url="http://localhost"
    ) as client:
        status = client.get("/api/nix/devices")
        assert status.status_code == 200
        assert status.json()["capture"]["available"] is False
        response = client.post(
            "/api/nix/captures", json={"device_id": DEVICE, "label": "Sample"}
        )
        assert response.status_code == 503
        assert "private directory" not in response.text
    capture.assert_not_called()
