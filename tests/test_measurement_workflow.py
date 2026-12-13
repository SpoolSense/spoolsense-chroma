import io
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.cli import main
from spoolsense_chroma.colors import hex_to_lab


def bundle():
    return {
        "schema_version": 1,
        "measurements": [
            {
                "id": "6c4cd9ba-df28-477b-9fd4-d67bcf0fc00a",
                "scope": "spool",
                "scope_id": "local:sample-a",
                "hex": "808080",
                "lab": list(hex_to_lab("#808080")),
                "lab_provenance": "derived",
                "td_mm": None,
                "source": "manual",
                "sample_type": "raw_filament",
                "measured_at": "2026-12-06T12:00:00Z",
                "sample_count": 3,
                "stability": "stable",
            }
        ],
    }


def run_cli(monkeypatch, capsys, *args):
    monkeypatch.setattr(
        "sys.argv", ["spoolsense-chroma", "measurements", *map(str, args)]
    )
    main()
    output = capsys.readouterr().out
    return json.loads(output) if output else None


def test_cli_measurement_import_export_resolve_and_idempotence(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "colors.sqlite3"
    source = tmp_path / "readings.json"
    source.write_text(json.dumps(bundle()))
    assert run_cli(monkeypatch, capsys, "import", source, "--db", database) == {
        "inserted": 1,
        "unchanged": 0,
    }
    assert run_cli(monkeypatch, capsys, "import", source, "--db", database) == {
        "inserted": 0,
        "unchanged": 1,
    }
    exported = run_cli(monkeypatch, capsys, "export", "--db", database)
    assert exported["measurements"][0]["hex"] == "#808080"
    assert exported["measurements"][0]["td_mm"] is None
    selected = run_cli(
        monkeypatch, capsys, "resolve", "--spool", "local:sample-a", "--db", database
    )
    assert selected["palette_values"]["lab_provenance"] == "derived"
    assert selected["measurement"]["scope_id"] == "local:sample-a"
    output = tmp_path / "exported.json"
    assert (
        run_cli(monkeypatch, capsys, "export", "--db", database, "--output", output)
        is None
    )
    assert json.loads(output.read_text()) == exported
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, capsys, "export", "--db", database, "--output", output)
    assert error.value.code == 2
    assert json.loads(output.read_text()) == exported
    capsys.readouterr()
    with TestClient(create_app(database, public=True)) as client:
        assert client.get("/api/filaments").json()["entries"] == []


def test_cli_measurement_reads_do_not_create_missing_database(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "missing.sqlite3"
    assert run_cli(monkeypatch, capsys, "export", "--db", database) == {
        "schema_version": 1,
        "measurements": [],
    }
    assert run_cli(
        monkeypatch, capsys, "resolve", "--spool", "local:missing", "--db", database
    ) == {
        "measurement": None,
        "palette_values": None,
    }
    assert not database.exists()


def test_cli_measurement_rejects_invalid_import_before_creating_database(
    tmp_path, monkeypatch, capsys
):
    database = tmp_path / "missing.sqlite3"
    source = tmp_path / "readings.json"
    data = bundle()
    data["measurements"][0]["td_mm"] = -1
    source.write_text(json.dumps(data))
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, capsys, "import", source, "--db", database)
    assert error.value.code == 2
    assert not database.exists()


def test_solver_and_swatch_export_preserve_derived_lab_provenance(tmp_path):
    measured = bundle()["measurements"][0]
    filament = {k: measured[k] for k in ("hex", "lab", "lab_provenance", "td_mm")}
    filament.update(name="Sample", material="PLA")
    with TestClient(
        create_app(tmp_path / "colors.sqlite3"), base_url="http://localhost"
    ) as client:
        settings = {"targets": ["#808080"], "filaments": [filament]}
        derived = client.post("/api/solve", json=settings)
        assert derived.status_code == 200
        plain = client.post(
            "/api/solve",
            json={
                **settings,
                "filaments": [{"name": "Sample", "hex": "#808080"}],
            },
        ).json()
        assert derived.json()["recipes"] == plain["recipes"]
        assert any("rather than measured Lab" in w for w in derived.json()["warnings"])
        exported = client.post("/api/swatches", json={**settings, "slicer": "orca"})
        assert exported.status_code == 200
        with ZipFile(io.BytesIO(exported.content)) as archive:
            saved = json.loads(archive.read("color-key.json"))["filaments"][0]
        assert saved["lab_provenance"] == "derived"
        assert saved["td_mm"] is None
        assert client.post("/api/filaments", json=filament).status_code == 201
        entry = client.get("/api/filaments").json()["entries"][0]
        assert entry["lab"] is None
        assert entry["lab_provenance"] is None
        assert entry["td_mm"] is None
        # A caller cannot present unrelated coordinates as hex-derived Lab.
        filament["lab"] = [10, 0, 0]
        assert client.post("/api/solve", json=settings).status_code == 422


def test_legacy_measured_lab_and_td_are_preserved(tmp_path):
    with TestClient(
        create_app(tmp_path / "colors.sqlite3"), base_url="http://localhost"
    ) as client:
        filament = {
            "name": "Measured sample",
            "hex": "#808080",
            "lab": [40, 1, 2],
            "td_mm": 2.5,
        }
        assert client.post("/api/filaments", json=filament).status_code == 201
        entry = client.get("/api/filaments").json()["entries"][0]
        assert entry["lab"] == [40, 1, 2]
        assert entry["lab_provenance"] == "measured"
        assert entry["td_mm"] == 2.5
        result = client.post(
            "/api/solve", json={"targets": ["#808080"], "filaments": [filament]}
        )
        assert result.status_code == 200
        assert not any(
            "rather than measured Lab" in w for w in result.json()["warnings"]
        )
