import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app


@pytest.fixture
def serial_metadata(monkeypatch):
    comports = Mock(return_value=[])
    monkeypatch.setitem(
        sys.modules,
        "serial.tools",
        SimpleNamespace(list_ports=SimpleNamespace(comports=comports)),
    )
    return comports


def test_public_nix_api_never_discovers(tmp_path, monkeypatch, serial_metadata):
    monkeypatch.delenv("CHROMA_PUBLIC", raising=False)
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as client:
        assert client.get("/api/config").json()["nix_available"] is False
        response = client.get("/api/nix/devices")
    assert response.status_code == 403
    serial_metadata.assert_not_called()


def test_nix_api_returns_only_opaque_candidates(tmp_path, monkeypatch, serial_metadata):
    monkeypatch.delenv("CHROMA_NIX_SESSION_FILE", raising=False)
    monkeypatch.setenv("CHROMA_PUBLIC", "1")
    with TestClient(
        create_app(tmp_path / "colors.sqlite3", public=False),
        base_url="http://localhost",
    ) as client:
        assert client.get("/api/config").json()["nix_available"] is True
        serial_metadata.assert_not_called()
        serial_metadata.return_value = [
            SimpleNamespace(
                device="/dev/usb-private-example",
                manufacturer="Nix Sensor",
                vid=1,
                pid=2,
                serial_number="private-example",
            )
        ]
        response = client.get("/api/nix/devices?show_paths=true")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "private-example" not in response.text
    payload = response.json()
    assert payload["transport"] == "usb"
    assert payload["capture"]["available"] is False
    assert "local session setup" in payload["capture"]["reason"]
    (device,) = payload["devices"]
    assert set(device) == {"id", "status", "transport"}
    assert len(device["id"]) == 24
    assert device["status"] == "candidate"
    assert device["transport"] == "usb"


def test_nix_api_empty_and_sanitized_failure(tmp_path, serial_metadata):
    with TestClient(
        create_app(tmp_path / "colors.sqlite3", public=False),
        base_url="http://localhost",
    ) as client:
        response = client.get("/api/nix/devices")
        assert response.status_code == 200
        assert response.json()["devices"] == []
        serial_metadata.side_effect = OSError("private-example")
        response = client.get("/api/nix/devices")
    assert response.status_code == 503
    assert response.json() == {"detail": "Could not enumerate USB serial devices"}


def test_nix_api_missing_dependency_reports_install_action(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "serial.tools", None)
    with TestClient(
        create_app(tmp_path / "colors.sqlite3", public=False),
        base_url="http://localhost",
    ) as client:
        response = client.get("/api/nix/devices")
    assert response.status_code == 503
    assert "uv sync --extra nix" in response.json()["detail"]
