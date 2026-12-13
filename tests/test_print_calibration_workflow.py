import io
import json
from copy import deepcopy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import hex_to_lab
from spoolsense_chroma.reader import CORE, read_3mf
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.writer import MODEL

BLUE = "#1166CC"
ORANGE = "#FF5500"
GREEN = "#00DD44"
VIOLET = "#C000FF"


def observation(target, indices, ratios, role="lookup"):
    return {
        "lab": list(hex_to_lab(target)),
        "indices": indices,
        "ratios": ratios,
        "print_run": f"fixture-{role}",
        "role": role,
    }


@pytest.fixture
def settings():
    context = {
        "printer": "Fixture printer",
        "process": "Fixture process",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.2,
        "slicer": "orca",
        "spool_ids": ["local:fixture-a", "local:fixture-b"],
    }
    filaments = [
        {"name": "Example black", "hex": "#000000"},
        {"name": "Example white", "hex": "#FFFFFF"},
    ]
    return {
        "targets": [BLUE, ORANGE, GREEN, VIOLET],
        "filaments": filaments,
        "step_percent": 50,
        "print_context": context,
        "calibration": {
            "schema_version": 1,
            "name": "Fixture measurements",
            "context": deepcopy(context),
            "filaments": deepcopy(filaments),
            "instrument": "Fixture colorimeter",
            "illuminant": "D65",
            "observer": "2",
            "samples": [
                observation(BLUE, [0, 1], [0.37, 0.63]),
                observation(ORANGE, [0], [1]),
                observation(GREEN, [0, 1], [0.5, 0.5]),
                observation(VIOLET, [0, 1], [0.38, 0.62], "holdout"),
                observation(BLUE, [1, 0], [0.63, 0.37], "holdout"),
            ],
        },
    }


@pytest.fixture
def client(tmp_path):
    db = tmp_path / "colors.sqlite3"
    with TestClient(create_app(db, public=True)) as http:
        yield http
    assert not db.exists()


def test_calibration_replaces_on_grid_and_plain_predictions_and_adds_off_grid_recipes(
    client, settings
):
    response = client.post("/api/solve", json=settings)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["mix_model"] == "yule-nielsen-n3+measured-lookup"
    assert "only to exact recipes" in result["warnings"][0]
    assert result["calibration_summary"] == {
        "name": "Fixture measurements",
        "context": settings["print_context"],
        "lookup_recipes": 3,
        "calibrated_targets": sum(recipe["calibrated"] for recipe in result["recipes"]),
        "target_count": 4,
    }
    off_grid, plain, on_grid, heldout = result["recipes"]
    for recipe, target, indices, ratios in (
        (off_grid, BLUE, [0, 1], [0.37, 0.63]),
        (plain, ORANGE, [0], [1]),
        (on_grid, GREEN, [0, 1], [0.5, 0.5]),
    ):
        assert recipe["calibrated"] is True and recipe["overridden"] is False
        assert recipe["indices"] == indices and recipe["ratios"] == ratios
        assert recipe["predicted_lab"] == pytest.approx(hex_to_lab(target))
        assert recipe["predicted_hex"] == target
        assert recipe["delta_e"] == pytest.approx(0, abs=1e-10)
    assert heldout["delta_e"] > 0
    assert heldout["ratios"] != [0.38, 0.62]

    limited = client.post("/api/solve", json={**settings, "max_components": 1})
    assert limited.status_code == 200
    assert all(len(recipe["indices"]) == 1 for recipe in limited.json()["recipes"])


def test_manual_override_uses_exact_measured_recipe_and_leaves_holdout_unmeasured(
    client, settings
):
    settings["targets"] = [BLUE, VIOLET, "#FFFFFF"]
    settings["overrides"] = {
        BLUE: {"indices": [1, 0], "ratios": [0.63, 0.37]},
        VIOLET: {"indices": [0, 1], "ratios": [0.38, 0.62]},
    }
    calibrated = client.post("/api/solve", json=settings)
    assert calibrated.status_code == 200
    measured, holdout, white = calibrated.json()["recipes"]
    assert measured["overridden"] and measured["calibrated"]
    assert measured["predicted_hex"] == BLUE
    assert measured["indices"] == [1, 0]
    assert not holdout["calibrated"] and holdout["overridden"]
    assert not white["calibrated"] and not white["overridden"]
    assert white["predicted_hex"] == "#FFFFFF"

    del settings["calibration"], settings["print_context"]
    uncalibrated = client.post("/api/solve", json=settings).json()
    assert uncalibrated["mix_model"] == "yule-nielsen-n3"
    assert "calibration_summary" not in uncalibrated
    assert all("calibrated" not in recipe for recipe in uncalibrated["recipes"])
    assert holdout == {**uncalibrated["recipes"][1], "calibrated": False}


@pytest.mark.parametrize(
    ("update", "message"),
    [
        (
            {"calibration": None},
            "both the calibration profile and active print context",
        ),
        (
            {"print_context": None},
            "both the calibration profile and active print context",
        ),
        ({"filaments": [{"name": "Different", "hex": "#000000"}]}, "palette differs"),
    ],
)
def test_solve_rejects_incomplete_or_mismatched_profile(
    client, settings, update, message
):
    response = client.post("/api/solve", json={**settings, **update})
    assert response.status_code == 422
    assert message in response.json()["detail"][0]["msg"]


@pytest.mark.parametrize("mismatch", ["layer_height_mm", "spool_ids"])
def test_context_mismatch_blocks_the_calibration_profile(client, settings, mismatch):
    context = settings["print_context"]
    context[mismatch] = (
        0.16 if mismatch == "layer_height_mm" else context[mismatch][::-1]
    )
    result = client.post("/api/solve", json=settings)
    assert result.status_code == 422
    assert "ordered physical spools differ" in result.json()["detail"][0]["msg"]


def color_key(content):
    with ZipFile(io.BytesIO(content)) as archive:
        return json.loads(archive.read("color-key.json"))


def test_build_from_exported_tile_numbers_and_inspect_holdout_report(client, settings):
    swatches = client.post(
        "/api/swatches",
        json={
            "targets": [BLUE, VIOLET],
            "filaments": settings["filaments"],
            "overrides": {
                BLUE: {"indices": [0, 1], "ratios": [0.37, 0.63]},
                VIOLET: {"indices": [0, 1], "ratios": [0.38, 0.62]},
            },
            "slicer": "orca",
        },
    )
    assert swatches.status_code == 200, swatches.text if swatches.is_error else ""
    key = color_key(swatches.content)
    assert "calibration" not in key and "print_context" not in key
    build = {
        "name": "Example calibration",
        "instrument": "Example colorimeter",
        "context": settings["print_context"],
        "key": key,
        "observations": [
            {
                "tile_number": tile,
                "lab": list(hex_to_lab(target)),
                "print_run": run,
                "role": role,
            }
            for tile, target, run, role in (
                (1, BLUE, "run-a", "lookup"),
                (1, BLUE, "run-b", "holdout"),
                (2, VIOLET, "run-b", "holdout"),
            )
        ],
    }
    built = client.post("/api/calibration/build", json=build)
    assert built.status_code == 200, built.text
    profile = built.json()["profile"]
    assert profile["samples"][0]["ratios"] == [0.37, 0.63]
    assert profile["samples"][0]["lab"] == pytest.approx(hex_to_lab(BLUE))
    assert profile["samples"][0]["indices"] == [0, 1]
    assert profile["filaments"][0]["manufacturer"] == "Manual"
    evaluation = built.json()["evaluation"]
    assert (
        evaluation["covered_holdout_samples"]
        == evaluation["uncovered_holdout_samples"]
        == 1
    )
    assert evaluation["paired_lookup_median_delta_e_2000"] == pytest.approx(0)
    assert evaluation["paired_baseline_median_delta_e_2000"] > 0
    assert client.post("/api/calibration/inspect", json=profile).json() == built.json()

    build["observations"][0]["lab"] = [True, 0, 0]
    assert client.post("/api/calibration/build", json=build).status_code == 422
    build["observations"][0]["lab"] = [52, 0, 0]
    build["observations"][0]["tile_number"] = 3
    assert client.post("/api/calibration/build", json=build).status_code == 422


def test_calibrated_exports_preserve_tiles_recipes_profile_and_context(
    client, settings
):
    geometry = swatch_3mf([BLUE, GREEN])
    settings["targets"] = [target["hex"] for target in read_3mf(geometry)["targets"]]
    settings["slicer"] = "orca"
    response = client.post(
        "/api/convert",
        files={"file": ("sample.3mf", geometry, "model/3mf")},
        data={"settings": json.dumps(settings)},
    )
    assert response.status_code == 200, response.text if response.is_error else ""
    assert {target["hex"] for target in read_3mf(response.content)["targets"]} == {
        BLUE,
        GREEN,
    }
    with ZipFile(io.BytesIO(response.content)) as archive:
        model = ET.fromstring(archive.read(MODEL))
    config = model.find(f"{{{CORE}}}metadata[@name='orca_published_config']")
    fields = dict(line.split(" = ", 1) for line in config.text.splitlines())
    colors = fields["filament_colour"].split(";")
    ratios = fields["filament_mixed_sublayer_ratios"].split(";")
    assert ratios[colors.index(BLUE)] == "0.37,0.63"
    assert ratios[colors.index(GREEN)] == "0.5,0.5"

    swatches = client.post("/api/swatches", json=settings)
    assert swatches.status_code == 200
    key = color_key(swatches.content)
    assert key["print_context"] == settings["print_context"]
    profile = client.post(
        "/api/calibration/inspect", json=settings["calibration"]
    ).json()["profile"]
    assert key["calibration"] == profile
    with ZipFile(io.BytesIO(swatches.content)) as archive:
        exported = archive.read("chroma-test-swatches-ss_chroma.3mf")
    assert {target["hex"] for target in read_3mf(exported)["targets"]} == {BLUE, GREEN}
    assert all(tile["calibrated"] for tile in key["tiles"])
    for tile in key["tiles"]:
        assert tile["predicted_lab"] == pytest.approx(hex_to_lab(tile["target_hex"]))

    build = {
        "name": "Fixture reprint",
        "instrument": "Fixture colorimeter",
        "context": {**settings["print_context"], "nozzle_mm": 0.6},
        "key": key,
        "observations": [
            {
                "tile_number": 1,
                "lab": [50, 0, 0],
                "print_run": "run-c",
                "role": "lookup",
            }
        ],
    }
    mismatch = client.post("/api/calibration/build", json=build)
    assert mismatch.status_code == 422
    assert "Swatch key print context differs" in mismatch.json()["detail"]
    assert (
        client.post("/api/swatches", json={**settings, "slicer": "bambu"}).status_code
        == 422
    )


def test_conversion_accepts_profile_with_long_print_run_labels(client, settings):
    profile = settings["calibration"]
    sample = profile["samples"][0]
    profile["samples"] = [
        {**sample, "print_run": f"{'é' * 150}{i}"} for i in range(160)
    ]
    settings["targets"] = [BLUE]
    settings["slicer"] = "orca"
    serialized = json.dumps(settings)
    assert len(serialized) > 128 * 1024
    assert client.post("/api/calibration/inspect", json=profile).status_code == 200

    converted = client.post(
        "/api/convert",
        files={"file": ("sample.3mf", swatch_3mf([BLUE]), "model/3mf")},
        data={"settings": serialized},
    )
    assert converted.status_code == 200
