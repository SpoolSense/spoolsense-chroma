import json

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.cli import main
from spoolsense_chroma.colors import Lab, hex_to_lab, lab_to_hex
from spoolsense_chroma.storage import ColorStore, FilamentColor
from spoolsense_chroma.sync import catalogue_path


def run_cli(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["spoolsense-chroma", *map(str, args)])
    main()


def test_add_lab_only_filament_preserves_measurement_and_zero_td(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "catalogue" / "colors.sqlite3"
    monkeypatch.setenv("CHROMA_DB", str(db))
    measured = Lab(52, 5, -7)
    settings = tmp_path / "filament.json"
    settings.write_text(
        json.dumps(
            {
                "name": " Example violet ",
                "manufacturer": " Example brand ",
                "material": "PLA+",
                "lab": measured,
                "td_mm": 0,
            }
        ),
        encoding="utf-8",
    )
    run_cli(monkeypatch, "filaments", "add", settings)
    added = json.loads(capsys.readouterr().out)
    assert added == {"id": "manual:1"}

    run_cli(monkeypatch, "search", "violet", "--brand", "Example brand")
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "total": 1,
        "entries": [
            {
                **added,
                "name": "Example violet",
                "manufacturer": "Example brand",
                "type": "PLA+",
                "material": "PLA+",
                "hex": lab_to_hex(measured),
                "lab": list(measured),
                "lab_provenance": "measured",
                "td_mm": 0.0,
                "origin": "manual",
            }
        ],
    }
    with TestClient(create_app(db), base_url="http://localhost") as client:
        assert client.get("/api/filaments").json()["entries"] == result["entries"]


def test_add_uses_hex_for_derived_lab_and_keeps_unknown_td(
    tmp_path, monkeypatch, capsys
):
    settings = tmp_path / "filament.json"
    settings.write_text(
        json.dumps(
            {
                "name": "Example blue",
                "hex": "1050c0",
                "lab": hex_to_lab("#1050C0"),
                "lab_provenance": "derived",
            }
        ),
        encoding="utf-8",
    )
    db = tmp_path / "catalogue.sqlite3"
    run_cli(monkeypatch, "filaments", "add", settings, "--db", db)
    capsys.readouterr()
    run_cli(monkeypatch, "search", "blue", "--db", db)
    (entry,) = json.loads(capsys.readouterr().out)["entries"]
    assert entry["hex"] == "#1050C0"
    assert entry["lab"] is None and entry["lab_provenance"] is None
    assert entry["td_mm"] is None


def test_override_uses_selected_catalogue_and_keeps_synced_record(
    tmp_path, monkeypatch, capsys
):
    db = tmp_path / "colors.sqlite3"
    ofd = catalogue_path(db, "ofd")
    upstream = FilamentColor("Example brand", "Grey", "PLA", None, "#808080")
    for path in (db, ofd):
        with ColorStore(path) as store:
            store.upsert_synced("example-id", upstream, {})

    run_cli(monkeypatch, "search", "grey", "--db", db, "--source", "ofd")
    (original,) = json.loads(capsys.readouterr().out)["entries"]
    entry_id = original["id"]
    settings = tmp_path / "filament.json"
    for hex_color in ("#717171", "#727272"):
        settings.write_text(
            json.dumps({"name": "Grey", "hex": hex_color}), encoding="utf-8"
        )
        run_cli(
            monkeypatch,
            "filaments",
            "add",
            settings,
            "--db",
            db,
            "--source",
            "ofd",
            "--override",
            entry_id,
        )
        assert json.loads(capsys.readouterr().out) == {"id": entry_id}

    refreshed = FilamentColor("Example brand", "Grey", "PLA", None, "#909090")
    with ColorStore(ofd) as store:
        store.upsert_synced("example-id", refreshed, {})
        (effective,) = store.entries()
        assert effective.id == entry_id and effective.origin == "manual"
        assert effective.color.hex_color == "#727272"
        (synced,), _ = store.search(include_manual=False)
        assert synced.color == refreshed
    with ColorStore(db) as store:
        (unchanged,) = store.entries()
        assert unchanged.color == upstream


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"name": "Grey"}, "Supply a hex color or measured Lab"),
        ({"hex": "invalid", "lab": [50, 0, 0]}, "six-digit RGB hex"),
        (
            {"lab": [50, 0, 0], "lab_provenance": "derived"},
            "Supply a hex color or measured Lab",
        ),
        ({"lab": [101, 0, 0]}, "Lab lightness"),
        ({"hex": "#000000", "td_mm": -1}, "td_mm"),
        ({"hex": "#000000", "td_mm": float("nan")}, "finite number"),
    ],
)
def test_invalid_record_leaves_no_database(
    tmp_path, monkeypatch, capsys, fields, message
):
    db = tmp_path / "colors.sqlite3"
    settings = tmp_path / "filament.json"
    settings.write_text(json.dumps({"name": "Grey", **fields}), encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, "filaments", "add", settings, "--db", db)
    output = capsys.readouterr()
    assert error.value.code == 2
    assert output.out == "" and message in output.err
    assert not db.exists()


def test_override_rejects_manual_and_unknown_source_ids(tmp_path, monkeypatch, capsys):
    db = tmp_path / "colors.sqlite3"
    settings = tmp_path / "filament.json"
    settings.write_text('{"name":"Grey","hex":"#808080"}', encoding="utf-8")
    run_cli(monkeypatch, "filaments", "add", settings, "--db", db)
    standalone_id = json.loads(capsys.readouterr().out)["id"]

    for entry_id, message in (
        (standalone_id, "Supply a source:ID from search"),
        ("source:missing", "was not found in filamentcolors"),
    ):
        with pytest.raises(SystemExit) as error:
            run_cli(
                monkeypatch,
                "filaments",
                "add",
                settings,
                "--db",
                db,
                "--override",
                entry_id,
            )
        output = capsys.readouterr()
        assert error.value.code == 2
        assert output.out == "" and message in output.err

    run_cli(monkeypatch, "filaments", "add", settings, "--db", db)
    second_id = json.loads(capsys.readouterr().out)["id"]
    assert standalone_id != second_id
    with ColorStore(db) as store:
        assert {entry.id for entry in store.entries()} == {standalone_id, second_id}
