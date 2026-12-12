import io
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.reader import CORE, read_3mf


@pytest.mark.parametrize("count", [1, 3, 40])
def test_color_samples_keep_exact_recipes_and_split_large_sets(tmp_path, count):
    targets = [f"#{i * 1024:06X}" for i in range(count)]
    recipe = {"indices": [0, 1], "ratios": [0.7, 0.3]}
    body = {
        "targets": targets, "slicer": "orca",
        "filaments": [{"name": "Black", "hex": "#000000"},
                      {"name": "White", "hex": "#FFFFFF"}],
        "overrides": {color: recipe for color in targets},
    }
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        response = http.post("/api/color-samples", json=body)
    assert response.status_code == 200, response.text
    if count <= 36:
        assert response.headers["content-type"] == "model/3mf"
        assert response.headers["content-disposition"].endswith('.3mf"')
        plates = [response.content]
    else:
        assert response.headers["content-type"] == "application/zip"
        with ZipFile(io.BytesIO(response.content)) as archive:
            paths = sorted(name for name in archive.namelist() if name.endswith(".3mf"))
            assert len(paths) == 2
            plates = [archive.read(name) for name in paths]
            for directory, expected_count in [("plate-01", 36), ("plate-02", 4)]:
                key = json.loads(archive.read(f"{directory}/color-key.json"))
                assert len(key["tiles"]) == expected_count
                assert [tile["number"] for tile in key["tiles"]] == list(range(1, expected_count + 1))
    exported = []
    for plate in plates:
        with ZipFile(io.BytesIO(plate)) as archive:
            audit = json.loads(archive.read("Metadata/chroma_prediction.json"))
        exported.extend(audit["targets"])
        assert all(r["indices"] == recipe["indices"] and r["ratios"] == recipe["ratios"]
                   for r in audit["recipes"])
        scene = read_3mf(plate, simplify=False)
        assert len(scene["meshes"]) == len(audit["targets"])
        assert all(max(v[2] for v in mesh["vertices"]) == pytest.approx(7.2)
                   for mesh in scene["meshes"])
    assert exported == targets
    assert not (tmp_path / "colors.sqlite3").exists()


def test_orca_samples_split_at_distinct_mix_slot_limit(tmp_path):
    targets = [f"#{i:06X}" for i in range(32)]
    recipes = [
        {"indices": [0, 1], "ratios": [p / 100, (100 - p) / 100]}
        for p in range(10, 40)
    ]
    recipes.extend([
        {"indices": [1, 0], "ratios": [0.9, 0.1]},
        {"indices": [0, 1], "ratios": [0.4, 0.6]},
    ])
    body = {
        "slicer": "orca",
        "filaments": [{"name": "Black", "hex": "#000000"},
                      {"name": "White", "hex": "#FFFFFF"}],
    }
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        single = http.post("/api/color-samples", json={
            **body, "targets": targets[:31], "overrides": dict(zip(targets[:31], recipes[:31], strict=True)),
        })
        multiple = http.post("/api/color-samples", json={
            **body, "targets": targets, "overrides": dict(zip(targets, recipes, strict=True)),
        })
    assert single.status_code == 200, single.text
    assert single.headers["content-type"] == "model/3mf"
    assert multiple.status_code == 200, multiple.text
    assert multiple.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(multiple.content)) as archive:
        paths = sorted(name for name in archive.namelist() if name.endswith(".3mf"))
        assert len(paths) == 2
        expected = [(targets[:31], recipes[:31], 32), (targets[31:], recipes[31:], 3)]
        for path, (plate_targets, plate_recipes, expected_slots) in zip(paths, expected, strict=True):
            with ZipFile(io.BytesIO(archive.read(path))) as plate:
                audit = json.loads(plate.read("Metadata/chroma_prediction.json"))
                model = ET.fromstring(plate.read("3D/3dmodel.model"))
            assert audit["targets"] == plate_targets
            for actual, recipe in zip(audit["recipes"], plate_recipes, strict=True):
                assert actual["indices"] == recipe["indices"]
                assert actual["ratios"] == recipe["ratios"]
            config = model.find(f"{{{CORE}}}metadata[@name='orca_published_config']")
            settings = dict(line.split(" = ", 1) for line in config.text.splitlines())
            assert len(settings["filament_colour"].split(";")) == expected_slots


@pytest.mark.parametrize("targets", [[], ["#000000", "#000000"], [f"#{i:06X}" for i in range(257)]])
def test_color_samples_reject_invalid_selection(tmp_path, targets):
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        response = http.post("/api/color-samples", json={
            "targets": targets, "slicer": "orca",
            "filaments": [{"name": "White", "hex": "#FFFFFF"}],
        })
    assert response.status_code == 422
