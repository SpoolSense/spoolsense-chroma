import json
import time

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.cli import main
from spoolsense_chroma.measurements import MeasurementStore
from spoolsense_chroma.scanner import ScannerService, SimulatedDriver, TD1SDriver
from spoolsense_chroma.storage import ColorStore


def test_simulated_scan_save_and_convert_uses_the_approved_reading(tmp_path):
    database = tmp_path / "readings.sqlite3"
    service = ScannerService(SimulatedDriver(interval_s=0))
    with TestClient(
        create_app(database, scanner_service=service), base_url="http://localhost"
    ) as client:
        device = client.get("/api/scanner").json()["devices"][0]
        started = client.post(
            "/api/scanner/captures",
            json={"device_id": device["id"], "scope_id": "local:example"},
        ).json()
        auth = {"X-Chroma-Scanner-Token": started["token"]}
        path = f"/api/scanner/captures/{started['id']}"
        deadline = time.monotonic() + 3
        while (state := client.get(path, headers=auth).json())["state"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.005)
        assert state["state"] == "complete"
        assert state["result"]["sample_count"] == 3
        assert state["result"]["stability"] == "stable"
        assert not database.exists()
        saved = client.post(path + "/save", headers=auth)
        assert saved.status_code == 200, saved.text
        value = saved.json()
        assert value["measurement"]["source"] == "simulated-td1s"
        assert value["measurement"]["scope_id"] == "simulated:local:example"
        assert value["measurement"]["raw_data"]["simulated"]
        with ColorStore(database) as store:
            ledger = MeasurementStore(store.connection)
            assert ledger.resolve(spool_id="local:example") is None
            assert ledger.resolve(spool_id="simulated:local:example") is not None
        scene = client.get("/api/demo").json()
        source = client.get("/api/demo.3mf").content
        settings = {
            "targets": [t["hex"] for t in scene["targets"]],
            "filaments": [{"name": "Simulated sample", **value["palette_values"]}],
            "slicer": "orca",
        }
        converted = client.post(
            "/api/convert",
            files={"file": ("test.3mf", source)},
            data={"settings": json.dumps(settings)},
        )
        assert converted.status_code == 200, converted.text
        assert converted.content.startswith(b"PK")


def test_cli_simulation_never_saves_measurements(tmp_path, monkeypatch, capsys):
    database = tmp_path / "readings.sqlite3"
    monkeypatch.setenv("CHROMA_DB", str(database))
    monkeypatch.setattr(
        "sys.argv", ["spoolsense-chroma", "scanner", "discover", "--simulate"]
    )
    main()
    assert json.loads(capsys.readouterr().out)["devices"][0]["simulated"]
    monkeypatch.setattr(
        "sys.argv",
        ["spoolsense-chroma", "scanner", "capture", "--simulate", "--timeout", "2"],
    )
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "complete"
    assert result["result"]["stability"] == "stable"
    assert not database.exists()


def test_cli_no_device_and_invalid_sample_count_are_actionable(monkeypatch, capsys):
    monkeypatch.delenv("CHROMA_SCANNER_SIMULATED", raising=False)
    monkeypatch.setattr(TD1SDriver, "discover", lambda self: [])
    monkeypatch.setattr("sys.argv", ["spoolsense-chroma", "scanner", "capture"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "Connect one TD1S" in capsys.readouterr().err
    monkeypatch.setattr(
        "sys.argv",
        ["spoolsense-chroma", "scanner", "capture", "--simulate", "--samples", "0"],
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "sample_count" in capsys.readouterr().err
