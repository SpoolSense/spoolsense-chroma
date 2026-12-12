from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi.testclient import TestClient

from spoolsense_chroma import app as app_module
from spoolsense_chroma.app import create_app
from spoolsense_chroma.demo import demo_3mf


def test_upload_slot_rejects_before_consuming_body(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_UPLOAD_CONCURRENCY", "1")
    entered_reader = Event()
    release_reader = Event()

    def blocked_reader(data):
        entered_reader.set()
        if not release_reader.wait(timeout=5):
            raise AssertionError("test did not release the held preview request")
        return {"ok": True}

    monkeypatch.setattr(app_module, "read_3mf", blocked_reader)
    app = create_app(tmp_path / "catalogue.sqlite3", public=True)
    consumed_body = Event()

    def body():
        consumed_body.set()
        yield b"second request body"

    with (
        TestClient(app, base_url="http://localhost") as http,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        held = pool.submit(http.post, "/api/preview", content=demo_3mf())
        try:
            assert entered_reader.wait(timeout=5)
            rejected = http.post("/api/preview", content=body())
            assert rejected.status_code == 503
            assert not consumed_body.is_set()
        finally:
            release_reader.set()
        assert held.result(timeout=5).status_code == 200


def test_compute_slot_released_after_value_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_COMPUTE_JOBS", "1")
    entered_reader = Event()
    release_reader = Event()
    calls = 0
    original_reader = app_module.read_3mf

    def blocked_reader(data):
        nonlocal calls
        calls += 1
        if calls == 1:
            entered_reader.set()
            if not release_reader.wait(timeout=5):
                raise AssertionError("test did not release the held compute request")
            raise ValueError("synthetic bad model")
        return original_reader(data)

    monkeypatch.setattr(app_module, "read_3mf", blocked_reader)
    app = create_app(tmp_path / "catalogue.sqlite3", public=True)

    with TestClient(app, base_url="http://localhost") as http:
        with ThreadPoolExecutor(max_workers=1) as pool:
            held = pool.submit(http.get, "/api/demo")
            try:
                assert entered_reader.wait(timeout=5)
                rejected = http.get("/api/demo")
                assert rejected.status_code == 503
            finally:
                release_reader.set()
            failed = held.result(timeout=5)
            assert failed.status_code == 400
            assert failed.json()["detail"] == "synthetic bad model"

        recovered = http.get("/api/demo")
        assert recovered.status_code == 200
        assert len(recovered.json()["targets"]) == 16
        assert recovered.json()["reference_test"]["height_mm"] == 7.2
