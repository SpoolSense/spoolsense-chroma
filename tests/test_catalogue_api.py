import threading

from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import Lab
from spoolsense_chroma.storage import ColorStore, FilamentColor
from spoolsense_chroma.sync import catalogue_path


def test_public_catalogue_excludes_private_overrides_and_supports_filters(tmp_path):
    path = tmp_path / "colors.sqlite3"
    with ColorStore(path) as store:
        for number, name in enumerate(["Blue", "Blue grey", "Red"], 1):
            store.upsert_synced(
                str(number),
                FilamentColor("Example", name, "PLA Silk", Lab(50, 2, 3), "#123456"),
                {"filament_type": {"parent_type": {"name": "PLA"}}},
            )
        store.save_manual(
            FilamentColor("Private", "Private label", "PLA", Lab(60, 0, 0), "#777777"),
            source_id="1",
        )
    with TestClient(create_app(path, public=True), base_url="http://localhost") as http:
        response = http.get("/api/filaments?q=blue&brand=EXAMPLE&type=PLA&limit=1")
        assert response.status_code == 200
        result = response.json()
        assert result["total"] == 2
        assert result["entries"][0]["name"] == "Blue"
        assert result["entries"][0]["material"] == "PLA"
        assert result["entries"][0]["type"] == "PLA Silk"
        assert result["entries"][0]["lab"] == [50, 2, 3]
        second = http.get("/api/filaments?q=blue&limit=1&offset=1").json()
        assert second["entries"][0]["name"] == "Blue grey"
        assert http.get("/api/filaments?q=Private").json()["total"] == 0
        assert http.get("/api/catalogue").json()["can_sync"] is False
        assert http.post("/api/catalogue/sync").status_code == 403
    with TestClient(
        create_app(path, public=False), base_url="http://localhost"
    ) as http:
        entries = http.get("/api/filaments?q=Private").json()["entries"]
        assert len(entries) == 1 and entries[0]["origin"] == "manual"


def test_background_refresh_returns_promptly_and_coalesces_requests(
    tmp_path, monkeypatch
):
    started, release = threading.Event(), threading.Event()
    calls = []

    def fake_sync(path, *, source):
        calls.append((path, source))
        started.set()
        assert release.wait(5)

    monkeypatch.setattr("spoolsense_chroma.app.sync_catalogue", fake_sync)
    with TestClient(
        create_app(tmp_path / "db", public=False), base_url="http://localhost"
    ) as http:
        try:
            first = http.post("/api/catalogue/sync")
            assert first.status_code == 202
            assert started.wait(1)
            assert http.get("/api/catalogue").json()["syncing"] is True
            assert http.get("/api/catalogue?source=ofd").json()["syncing"] is False
            assert http.post("/api/catalogue/sync").status_code == 202
            assert calls == [(tmp_path / "db", "filamentcolors")]
        finally:
            release.set()


def test_catalogue_source_selects_cache_and_validates_source(tmp_path):
    path = tmp_path / "colors.sqlite3"
    for source, name in [("ofd", "Ocean Blue"), ("filamentcolors", "Ice Blue")]:
        with ColorStore(catalogue_path(path, source)) as store:
            store.upsert_synced(
                "1", FilamentColor("Example", name, "PLA", None, "#123456"), {}
            )

    with TestClient(
        create_app(path, public=False), base_url="http://localhost"
    ) as http:
        config = http.get("/api/config").json()
        assert config["default_catalogue"] == "ofd"
        assert "ofd" in config["catalogues"]
        assert http.get("/api/catalogue?source=ofd").json()["count"] == 1
        assert (
            http.get("/api/filaments?source=ofd").json()["entries"][0]["name"]
            == "Ocean Blue"
        )
        assert http.get("/api/filaments").json()["entries"][0]["name"] == "Ice Blue"
        for route in ("/api/catalogue", "/api/filaments"):
            assert http.get(f"{route}?source=unknown").status_code == 422
        assert http.post("/api/catalogue/sync?source=unknown").status_code == 422


def test_pi_concurrency_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_COMPUTE_JOBS", "1")
    monkeypatch.setenv("CHROMA_UPLOAD_CONCURRENCY", "2")
    with TestClient(create_app(tmp_path / "db"), base_url="http://localhost") as http:
        config = http.get("/api/config").json()
        assert config["compute_jobs"] == 1
        assert config["upload_concurrency"] == 2
