import io
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import delta_e_2000, hex_to_lab, lab_to_hex
from spoolsense_chroma.limits import MAX_FILAMENTS
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.reader import CORE, read_3mf
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.writer import MODEL


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        yield http


@pytest.fixture
def settings():
    return {
        "targets": ["#FFFFFF", "#636363", "#000000"],
        "filaments": [
            {"name": "Black", "hex": "#000000"},
            {"name": "White", "hex": "#FFFFFF"},
        ],
        "step_percent": 25,
    }


def test_overrides_replace_only_matching_targets_and_recompute_the_prediction(
    client, settings
):
    settings["targets"].append("ffffff")
    auto = client.post("/api/solve", json=settings)
    assert auto.status_code == 200
    automatic = auto.json()["recipes"]
    response = client.post(
        "/api/solve",
        json={
            **settings,
            "overrides": {
                "ffffff": {"indices": [0], "ratios": [1]},
                "#636363": {"indices": [1, 0], "ratios": [0.31, 1 - 0.31]},
            },
        },
    )
    assert response.status_code == 200
    plain, mixed, unchanged, duplicate = response.json()["recipes"]
    assert automatic[0]["indices"] == [1]
    assert plain == duplicate
    assert plain["indices"] == [0] and plain["ratios"] == [1]
    assert plain["predicted_hex"] == "#000000"
    assert plain["delta_e"] == pytest.approx(100)
    assert plain["overridden"] is True and plain["out_of_gamut"] is True
    assert unchanged == automatic[2]
    assert unchanged["overridden"] is False

    assert mixed["overridden"] is True
    assert mixed["indices"] == [1, 0] and mixed["ratios"] == [0.31, 0.69]
    predicted = YuleNielsenMixingModel().predict(
        [hex_to_lab("#FFFFFF"), hex_to_lab("#000000")], [0.31, 0.69]
    )
    distance = delta_e_2000(hex_to_lab("#636363"), predicted)
    assert mixed["predicted_lab"] == pytest.approx(predicted)
    assert mixed["predicted_hex"] == lab_to_hex(predicted)
    assert mixed["delta_e"] == pytest.approx(distance)
    assert mixed["out_of_gamut"] is (distance > 15)


def test_three_component_override_uses_the_highest_physical_slot(client, settings):
    settings["targets"] = ["#000000"]
    settings["filaments"] += [{"name": "Red", "hex": "#FF0000"}] * (MAX_FILAMENTS - 2)
    response = client.post(
        "/api/solve",
        json={
            **settings,
            "overrides": {
                "#000000": {
                    "indices": [0, 1, MAX_FILAMENTS - 1],
                    "ratios": [0.1, 0.17, 0.73],
                }
            },
        },
    )
    assert response.status_code == 200
    (recipe,) = response.json()["recipes"]
    assert recipe["overridden"] is True
    assert recipe["indices"] == [0, 1, MAX_FILAMENTS - 1]
    assert recipe["ratios"] == [0.1, 0.17, 0.73]


@pytest.mark.parametrize(
    ("indices", "ratios"),
    [
        ([], []),
        ([0, 0], [0.5, 0.5]),
        ([0, 1], [1]),
        ([-1], [1]),
        ([2], [1]),
        ([MAX_FILAMENTS], [1]),
        ([True], [1]),
        ([0.0], [1]),
        ([0], [True]),
        ([0], ["1"]),
        ([0], [float("nan")]),
        ([0], [float("inf")]),
        ([0], [1.01]),
        ([0, 1], [0.09, 0.91]),
        ([0, 1], [0.441, 0.559]),
        ([0, 1], [0.4, 0.59]),
        ([0, 1, 2, 3], [0.25] * 4),
    ],
)
def test_solve_rejects_invalid_override_slots_and_ratios(
    client, settings, indices, ratios
):
    settings["overrides"] = {"#FFFFFF": {"indices": indices, "ratios": ratios}}
    response = client.post(
        "/api/solve",
        # Use raw JSON here to check that non-finite values are rejected by the API.
        content=json.dumps(settings),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert all(
        set(error) == {"type", "loc", "msg"} for error in response.json()["detail"]
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"#FFFFFF": {"indices": [0, 1], "ratios": [0.5, 0.5]}},
        {"#112233": {"indices": [0], "ratios": [1]}},
        {"FFF": {"indices": [0], "ratios": [1]}},
        {
            "#FFFFFF": {"indices": [0], "ratios": [1]},
            "ffffff": {"indices": [1], "ratios": [1]},
        },
    ],
)
def test_solve_rejects_incompatible_override_mapping(client, settings, overrides):
    response = client.post(
        "/api/solve", json={**settings, "max_components": 1, "overrides": overrides}
    )
    assert response.status_code == 422


def assert_orca_override_project(project, mixed_hex):
    assert {target["hex"] for target in read_3mf(project)["targets"]} == {
        "#000000",
        mixed_hex,
    }
    with ZipFile(io.BytesIO(project)) as archive:
        model = etree.fromstring(archive.read(MODEL))
    config = model.find(f"{{{CORE}}}metadata[@name='orca_published_config']")
    assert config is not None
    metadata = dict(line.split(" = ", 1) for line in config.text.splitlines())
    assert metadata["filament_colour"].split(";") == ["#000000", "#FFFFFF", mixed_hex]
    assert metadata["filament_mixed_components"].split(";") == ["", "", "1,2"]
    assert metadata["filament_mixed_sublayer_ratios"].split(";") == [
        "",
        "",
        "0.31,0.69",
    ]


def test_orca_project_and_swatch_archive_use_the_manual_recipes(client, settings):
    original = swatch_3mf(["#FFFFFF", "#636363"])
    settings["targets"] = [target["hex"] for target in read_3mf(original)["targets"]]
    settings["overrides"] = {
        "#FFFFFF": {"indices": [0], "ratios": [1]},
        "#636363": {"indices": [1, 0], "ratios": [0.69, 0.31]},
    }
    result = client.post("/api/solve", json=settings)
    assert result.status_code == 200
    recipes = dict(zip(settings["targets"], result.json()["recipes"], strict=True))
    mixed_hex = recipes["#636363"]["predicted_hex"]
    assert mixed_hex not in {"#000000", "#FFFFFF", "#636363"}

    export_settings = {**settings, "slicer": "orca"}
    conversion = client.post(
        "/api/convert",
        files={"file": ("original.3mf", original, "model/3mf")},
        data={"settings": json.dumps(export_settings)},
    )
    assert conversion.status_code == 200
    assert_orca_override_project(conversion.content, mixed_hex)

    response = client.post("/api/swatches", json=export_settings)
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as archive:
        swatches = archive.read("chroma-test-swatches-ss_chroma.3mf")
        tiles = json.loads(archive.read("color-key.json"))["tiles"]
    assert_orca_override_project(swatches, mixed_hex)
    for tile in tiles:
        expected = recipes[tile["target_hex"]]
        assert tile["overridden"] is True
        assert tile["physical_slots"] == [index + 1 for index in expected["indices"]]
        assert tile["ratios"] == expected["ratios"]
        assert tile["predicted_hex"] == expected["predicted_hex"]
