import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.cli import main
from spoolsense_chroma.limits import MAX_FILAMENTS


@pytest.fixture
def palette_settings():
    return {
        "targets": ["ffffff", "eaeaea", "ff0000", "ffffff"],
        "filaments": [{"name": "Black", "hex": "000000"}] * 8
        + [
            {
                "name": " White ",
                "hex": "ffffff",
                "lab": [100, 0, 0],
                "material": "PETG",
            }
        ],
        "step_percent": 5,
        "max_components": 2,
    }


def run_cli(monkeypatch, path, *options):
    monkeypatch.setattr("sys.argv", ["spoolsense-chroma", "solve", str(path), *options])
    main()


def test_solve_json_matches_api_and_preserves_target_and_slot_order(
    tmp_path, monkeypatch, capsys, palette_settings
):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps(palette_settings), encoding="utf-8")
    db = tmp_path / "colors.sqlite3"
    monkeypatch.setenv("CHROMA_DB", str(db))

    run_cli(monkeypatch, settings, "--json")
    output = json.loads(capsys.readouterr().out)

    with TestClient(create_app(db, public=True)) as client:
        response = client.post("/api/solve", json=palette_settings)
    assert response.status_code == 200
    api = response.json()
    assert output["mix_model"] == api["mix_model"]
    assert output["warnings"] == api["warnings"]
    assert any("Mixed materials" in warning for warning in output["warnings"])
    assert output["filaments"][0] == {
        "name": "Black",
        "manufacturer": "Manual",
        "material": "PLA",
        "hex": "#000000",
        "lab": None,
        "lab_provenance": None,
        "td_mm": None,
    }
    assert output["filaments"][8] == {
        "name": "White",
        "manufacturer": "Manual",
        "material": "PETG",
        "hex": "#FFFFFF",
        "lab": [100, 0, 0],
        "lab_provenance": "measured",
        "td_mm": None,
    }

    plain, mixed, poor, repeated = output["recipes"]
    assert [recipe["target_hex"] for recipe in output["recipes"]] == [
        "#FFFFFF",
        "#EAEAEA",
        "#FF0000",
        "#FFFFFF",
    ]
    assert plain == repeated
    assert plain["indices"] == [8] and plain["ratios"] == [1.0]
    # The 5% grid excludes a 5% share even though it would predict a closer gray.
    assert mixed["indices"] == [0, 8] and mixed["ratios"] == [0.1, 0.9]
    assert poor["out_of_gamut"] and poor["delta_e"] > 15
    for recipe, api_recipe in zip(output["recipes"], api["recipes"], strict=True):
        assert {
            key: value for key, value in recipe.items() if key != "target_hex"
        } == api_recipe
    assert not db.exists()


def test_solve_table_shows_percentages_predictions_and_warnings(
    tmp_path, monkeypatch, capsys, palette_settings
):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps(palette_settings), encoding="utf-8")

    run_cli(monkeypatch, settings)
    header, plain, mix, poor, repeated, _, model_warning, *warnings = (
        capsys.readouterr().out.splitlines()
    )

    assert header.split() == ["Target", "Predicted", "ΔE2000", "Match", "Recipe"]
    assert plain.startswith("#FFFFFF   #FFFFFF") and "Slot 9 100%" in plain
    assert mix.startswith("#EAEAEA   #DEDEDE") and "Slot 1 10%, Slot 9 90%" in mix
    assert poor.startswith("#FF0000") and "Poor match" in poor
    assert repeated == plain
    assert model_warning.startswith("Warning: Experimental layer-mixing model")
    assert any("Mixed materials selected" in warning for warning in warnings)


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"targets": ["#123"]}, "targets"),
        ({"targets": ["000000"] * 257}, "targets"),
        (
            {"filaments": [{"name": "Black", "hex": "000000"}] * (MAX_FILAMENTS + 1)},
            "filaments",
        ),
        (
            {
                "filaments": [
                    {"name": "Black", "hex": "000000", "lab": [0, float("nan"), 0]}
                ]
            },
            "filaments.0.lab",
        ),
        ({"step_percent": True}, "step_percent"),
        ({"max_components": 4}, "max_components"),
    ],
)
def test_solve_rejects_invalid_settings(
    tmp_path, monkeypatch, capsys, overrides, field
):
    settings = tmp_path / "settings.json"
    body = {
        "targets": ["000000"],
        "filaments": [{"name": "Black", "hex": "000000"}],
        **overrides,
    }
    settings.write_text(json.dumps(body), encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, settings, "--json")
    output = capsys.readouterr()
    assert error.value.code == 2
    assert output.out == ""
    assert "Invalid solve settings" in output.err
    assert f"\n{field}:" in output.err or f"\n{field}." in output.err


def test_solve_rejects_missing_malformed_and_oversized_files(
    tmp_path, monkeypatch, capsys
):
    settings = tmp_path / "settings.json"
    for data, message in (
        (None, "Cannot read solve settings"),
        (b"{", "Invalid JSON"),
        (b" " * (128 * 1024 + 1), "Solve settings exceed 128 KiB"),
    ):
        if data is not None:
            settings.write_bytes(data)
        with pytest.raises(SystemExit) as error:
            run_cli(monkeypatch, settings)
        output = capsys.readouterr()
        assert error.value.code == 2
        assert output.out == ""
        assert message in output.err
        assert "settings.json" in output.err


def test_solve_runs_without_server_settings(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    settings.write_text(
        '{"targets": ["#000000"], "filaments": [{"name": "Black", "hex": "#000000"}]}',
        encoding="utf-8",
    )
    monkeypatch.setenv("CHROMA_COMPUTE_JOBS", "invalid")
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "from spoolsense_chroma.cli import main; main()",
            "solve",
            str(settings),
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(completed.stdout)["recipes"][0]["target_hex"] == "#000000"
