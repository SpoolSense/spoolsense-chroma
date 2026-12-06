import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.inventory import (
    InventoryConfigurationError,
    SpoolmanClient,
    normalize_inventory_url,
)
from spoolsense_chroma.inventory_api import InventoryAccess
from spoolsense_chroma.inventory_settings import (
    ConnectionSettings,
    InventorySettingsStore,
    SettingsInput,
)


@pytest.fixture
def configured(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("CHROMA_SPOOLMAN_"):
            monkeypatch.delenv(key)
    requests, clients = [], []

    def respond(request):
        requests.append(request)
        if request.url.host == "offline.invalid":
            raise httpx.ConnectError("private error", request=request)
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "healthy"})
        return httpx.Response(
            200, json=[{"id": 17, "filament": {"id": 3, "color_hex": "AABBCC"}}]
        )

    def factory(*args, **kwargs):
        client = SpoolmanClient(*args, **kwargs, transport=httpx.MockTransport(respond))
        clients.append(client)
        return client

    monkeypatch.setattr("spoolsense_chroma.inventory_api.SpoolmanClient", factory)
    return tmp_path / "db", requests, clients


def connection(client, url="https://first.invalid", **extra):
    return client.post("/api/inventory/settings", json={"url": url, **extra})


def test_save_applies_immediately_and_restores_without_network_or_token_echo(
    configured,
):
    path, requests, clients = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        assert client.get("/api/inventory/settings").json()["source"] == "default"
        response = connection(client, token="fixture-secret")
        assert response.status_code == 200
        assert response.json()["auth_configured"]
        assert "fixture-secret" not in response.text
        assert requests == []
        assert client.get("/api/inventory/status").json()["available"]
        assert all(
            r.headers["Authorization"] == "Bearer fixture-secret" for r in requests
        )
        assert client.get("/api/inventory/spools").json()["spools"][0]["spool_id"] == 17
    store = InventorySettingsStore(path)
    if os.name == "posix":
        assert store.path.stat().st_mode & 0o777 == 0o600
    with TestClient(create_app(path), base_url="http://localhost") as client:
        result = client.get("/api/inventory/settings")
        assert result.json()["url"] == "https://first.invalid"
        assert result.json()["source"] == "saved"
        assert "fixture-secret" not in result.text
    assert all(c._http is None or c._http.is_closed for c in clients)
    assert not path.exists()


def test_draft_test_never_saves_or_changes_active_connection(configured):
    path, requests, clients = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        connection(client, token="fixture-secret")
        before = InventorySettingsStore(path).path.read_bytes()
        result = client.post(
            "/api/inventory/settings/test", json={"url": "https://second.invalid"}
        )
        assert result.json()["available"]
        assert clients[-1]._http.is_closed
        assert all(
            r.url.host == "second.invalid" and "Authorization" not in r.headers
            for r in requests
        )
        assert InventorySettingsStore(path).path.read_bytes() == before
        assert (
            client.get("/api/inventory/settings").json()["url"]
            == "https://first.invalid"
        )
        result = client.post(
            "/api/inventory/settings/test", json={"url": "https://offline.invalid"}
        )
        assert result.status_code == 200 and not result.json()["available"]
        assert "private error" not in result.text
        assert clients[-1]._http.is_closed
        assert connection(client, "https://offline.invalid").status_code == 200
        assert not client.get("/api/inventory/status").json()["available"]


def test_tokens_retained_only_for_same_normalized_server_and_can_be_cleared(configured):
    path, requests, _ = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        connection(client, token="fixture-secret")
        assert connection(client, "https://first.invalid/api/v1/", token=None).json()[
            "auth_configured"
        ]
        assert (
            connection(client, "https://first.invalid/proxy").json()["auth_configured"]
            is False
        )
        connection(client, "https://first.invalid/proxy", token="new-secret")
        assert (
            connection(client, "https://first.invalid/proxy", clear_token=True).json()[
                "auth_configured"
            ]
            is False
        )
        assert requests == []


def test_environment_fallback_saved_override_and_explicit_disconnect(
    configured, monkeypatch
):
    path, _, _ = configured
    monkeypatch.setenv("CHROMA_SPOOLMAN_URL", "https://environment.invalid")
    monkeypatch.setenv("CHROMA_SPOOLMAN_TOKEN", "env-secret")
    with TestClient(create_app(path), base_url="http://localhost") as client:
        settings = client.get("/api/inventory/settings").json()
        assert settings["source"] == "environment" and settings["auth_configured"]
        assert connection(client, "").json()["auth_configured"] is False
    with TestClient(create_app(path), base_url="http://localhost") as client:
        assert client.get("/api/inventory/settings").json()["url"] == ""
        assert not client.get("/api/inventory/status").json()["configured"]


@pytest.mark.parametrize(
    "body",
    [
        {"url": "https://user:fixture-secret@inventory.invalid"},
        {"url": "https://inventory.invalid?token=fixture-secret"},
        {"url": "file:///fixture-secret"},
        {"url": "https://inventory.invalid", "token": {"fixture-secret": True}},
        {
            "url": "https://inventory.invalid",
            "token": "fixture-secret",
            "unexpected": True,
        },
        {
            "url": "https://inventory.invalid",
            "token": "fixture-secret",
            "clear_token": True,
        },
        {"url": "https://inventory.invalid", "token": "fixture-secret\n"},
        {
            "url": "https://inventory.invalid",
            "token": "fixture-secret",
            "clear_token": "false",
        },
    ],
)
def test_invalid_settings_do_not_echo_inputs_persist_or_contact_network(
    configured, body
):
    path, requests, _ = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        for suffix in ("", "/test"):
            result = client.post("/api/inventory/settings" + suffix, json=body)
            assert result.status_code in (400, 503)
            assert "fixture-secret" not in result.text
        assert requests == []
        assert not InventorySettingsStore(path).path.exists()


def test_malformed_saved_settings_fail_closed_and_can_be_replaced(
    configured, monkeypatch
):
    path, requests, _ = configured
    store = InventorySettingsStore(path)
    store.path.write_text('{"url":"fixture-secret"}')
    monkeypatch.setenv("CHROMA_SPOOLMAN_URL", "https://environment.invalid")
    with TestClient(create_app(path), base_url="http://localhost") as client:
        result = client.get("/api/inventory/settings")
        assert "fixture-secret" not in result.text
        assert result.json()["url"] == ""
        assert not client.get("/api/inventory/status").json()["available"]
        assert requests == []
        assert connection(client).status_code == 200
        assert client.get("/api/inventory/status").json()["available"]


def test_oversized_environment_does_not_break_app(configured, monkeypatch):
    path, _, _ = configured
    monkeypatch.setenv("CHROMA_SPOOLMAN_URL", "https://environment.invalid")
    monkeypatch.setenv("CHROMA_SPOOLMAN_TOKEN", "fixture-secret" * 400)
    with TestClient(create_app(path), base_url="http://localhost") as client:
        result = client.get("/api/inventory/settings")
        assert result.status_code == 200 and result.json()["message"]
        assert "fixture-secret" not in result.text
        assert connection(client).status_code == 200


def test_failed_atomic_write_keeps_old_file_and_active_client(configured, monkeypatch):
    path, requests, clients = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        connection(client, token="fixture-secret")
        before = InventorySettingsStore(path).path.read_bytes()

        def fail(*args):
            raise OSError("sensitive path")

        monkeypatch.setattr("spoolsense_chroma.inventory_settings.os.replace", fail)
        result = connection(client, "https://second.invalid")
        assert result.status_code == 503 and "sensitive path" not in result.text
        assert clients[-1]._http.is_closed
        assert InventorySettingsStore(path).path.read_bytes() == before
        assert not list(path.parent.glob("*.tmp"))
        assert client.get("/api/inventory/status").json()["available"]
        assert requests[-1].url.host == "first.invalid"


def test_public_and_cross_origin_settings_requests_do_not_read_write_or_connect(
    configured, monkeypatch
):
    path, requests, clients = configured
    with TestClient(create_app(path), base_url="http://localhost") as client:
        assert (
            client.post(
                "/api/inventory/settings",
                json={"url": "https://first.invalid"},
                headers={"Origin": "https://untrusted.invalid"},
            ).status_code
            == 403
        )

    def forbidden(*args):
        raise AssertionError("Public deployment must not load private settings")

    monkeypatch.setattr(InventorySettingsStore, "load", forbidden)
    with TestClient(
        create_app(path, public=True), base_url="http://localhost"
    ) as client:
        assert client.get("/api/inventory/settings").status_code == 403
        for suffix in ("", "/test"):
            assert (
                client.post(
                    "/api/inventory/settings" + suffix,
                    json={"url": "https://first.invalid"},
                ).status_code
                == 403
            )
    assert not requests and len(clients) == 1
    assert not InventorySettingsStore(path).path.exists()


def test_save_waits_for_inflight_lookup_before_closing_client(tmp_path):
    started, release = Event(), Event()

    class SlowClient:
        closed = False

        def status(self):
            started.set()
            assert release.wait(2)
            assert not self.closed
            return {"configured": True}

        def close(self):
            self.closed = True

    previous = SlowClient()
    access = InventoryAccess(tmp_path / "db", client=previous)
    try:
        with ThreadPoolExecutor(2) as pool:
            read = pool.submit(access.invoke, "status")
            assert started.wait(2)
            save = pool.submit(access.update_settings, SettingsInput(url=""), save=True)
            assert not previous.closed
            release.set()
            assert read.result()["configured"]
            assert save.result()["url"] == ""
            assert previous.closed
    finally:
        release.set()
        access.close()


def test_ambiguous_api_path_rejected_and_settings_have_private_repr():
    with pytest.raises(InventoryConfigurationError):
        normalize_inventory_url("https://inventory.invalid/api/v1/api/v1")
    assert "fixture-secret" not in repr(ConnectionSettings(token="fixture-secret"))
    assert "fixture-secret" not in repr(SettingsInput(url="", token="fixture-secret"))
