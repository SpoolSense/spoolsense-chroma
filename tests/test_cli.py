import json

import pytest

from spoolsense_chroma.cli import main
from spoolsense_chroma.storage import ColorStore, FilamentColor
from spoolsense_chroma.sync import catalogue_path


def test_search_cli_filters_and_reports_empty_cache(tmp_path, monkeypatch, capsys):
    path = tmp_path / "catalogue.sqlite3"
    monkeypatch.setattr("sys.argv", ["spoolsense-chroma", "search", "--db", str(path)])
    main()
    assert json.loads(capsys.readouterr().out) == {"total": 0, "entries": []}
    assert not path.exists()
    with ColorStore(path) as store:
        store.upsert_synced(
            "1",
            FilamentColor("Example", "White", "Silk PLA", None, "FFFFFF"),
            {"filament_type": {"parent_type": {"name": "PLA"}}},
        )
    monkeypatch.setattr(
        "sys.argv",
        [
            "spoolsense-chroma",
            "search",
            "white",
            "--db",
            str(path),
            "--brand",
            "example",
            "--type",
            "PLA",
        ],
    )
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["total"] == 1
    assert result["entries"][0]["lab"] is None
    assert result["entries"][0]["hex"] == "#FFFFFF"


def test_sync_cli_reports_failure_exit_status(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        "spoolsense_chroma.sync.sync_catalogue",
        lambda *args, **kwargs: {"error": "Offline"},
    )
    monkeypatch.setattr(
        "sys.argv", ["spoolsense-chroma", "sync", "--db", str(tmp_path / "db")]
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out)["error"] == "Offline"


def test_cli_searches_requested_database(tmp_path, monkeypatch, capsys):
    path = tmp_path / "colors.sqlite3"
    with ColorStore(catalogue_path(path, "ofd")) as store:
        store.upsert_synced(
            "1", FilamentColor("Example", "Blue", "PLA", None, "#123456"), {}
        )
    monkeypatch.setattr(
        "sys.argv",
        ["spoolsense-chroma", "search", "--db", str(path), "--source", "ofd"],
    )
    main()
    assert json.loads(capsys.readouterr().out)["entries"][0]["name"] == "Blue"
    assert not path.exists()
