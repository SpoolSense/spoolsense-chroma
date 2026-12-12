import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app


def client(db, *, public=False):
    return TestClient(create_app(db, public=public), base_url="http://localhost")


def test_selection_is_disabled_until_saved_and_survives_restart(tmp_path):
    db = tmp_path / "colors.sqlite3"
    selection = {"source": "nix", "enabled": True, "device_id": "example-device"}
    with client(db) as app:
        response = app.get("/api/hardware/settings")
        assert response.json() == {"source": "td1s", "enabled": False, "device_id": ""}
        assert response.headers["cache-control"] == "no-store"
        assert not list(tmp_path.iterdir())
        assert app.post("/api/hardware/settings", json=selection).json() == selection
    with client(db) as app:
        assert app.get("/api/hardware/settings").json() == selection
        selection["enabled"] = False
        assert app.post("/api/hardware/settings", json=selection).json() == selection


@pytest.mark.parametrize("values", [
    {"enabled": True}, {"source": "unknown"}, {"enabled": "yes"},
    {"device_id": "bad\nvalue"}, {"device_id": " bad "}, {"extra": "ignored?"},
])
def test_invalid_selection_is_rejected_without_writing(tmp_path, values):
    with client(tmp_path / "colors.sqlite3") as app:
        assert app.post("/api/hardware/settings", json=values).status_code == 422
    assert not list(tmp_path.iterdir())


def test_public_site_cannot_read_or_save_hardware(tmp_path):
    with client(tmp_path / "colors.sqlite3", public=True) as app:
        assert app.get("/api/hardware/settings").status_code == 403
        assert app.post("/api/hardware/settings", json={}).status_code == 403
    assert not list(tmp_path.iterdir())


def test_unreadable_settings_are_reported_and_write_failure_preserves_selection(tmp_path, monkeypatch):
    from spoolsense_chroma import hardware_settings

    db = tmp_path / "colors.sqlite3"
    path = db.with_name(db.name + ".hardware-settings.json")
    path.write_text("not valid JSON")
    with client(db) as app:
        assert app.get("/api/hardware/settings").status_code == 503
        assert app.post("/api/hardware/settings", json={}).status_code == 200
        original = path.read_bytes()

        def denied(*args):
            raise PermissionError

        monkeypatch.setattr(hardware_settings.os, "replace", denied)
        response = app.post("/api/hardware/settings", json={"source": "nix"})
        assert response.status_code == 503
        assert path.read_bytes() == original
        assert list(tmp_path.iterdir()) == [path]
