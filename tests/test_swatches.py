import io
import json
from collections import Counter
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.reader import read_3mf
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.writer import convert_3mf


@pytest.mark.parametrize("count", [1, 12, 36])
def test_numbered_tiles_have_closed_outward_shells_and_upright_height(count):
    colors = [f"#{i:06X}" for i in range(count)]
    scene = read_3mf(swatch_3mf(colors), simplify=False)
    assert not scene["warnings"]
    assert {t["hex"] for t in scene["targets"]} == set(colors)
    assert len(scene["meshes"]) == count
    for i, mesh in enumerate(scene["meshes"]):
        assert mesh["name"] == f"Tile {i + 1:02d}"
        vertices = mesh["vertices"]
        assert max(v[2] for v in vertices) == pytest.approx(7.2)
        assert min(v[2] for v in vertices) == 0
        edges = Counter()
        volume = 0
        for face in mesh["triangles"]:
            a, b, c = [vertices[j] for j in face]
            volume += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                + a[1] * (b[2] * c[0] - b[0] * c[2])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6
            for j in range(3):
                edges[(face[j], face[(j + 1) % 3])] += 1
        assert volume > 600
        assert all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items())


def test_swatch_export_uses_same_recipes_as_solve_and_has_numbered_key(tmp_path):
    body = {
        "targets": ["#808080", "#FFFFFF", "#FF3333"],
        "filaments": [
            {"name": "Black", "hex": "#000000"},
            {"name": "White", "hex": "#FFFFFF"},
            {"name": "Red", "hex": "#FF0000"},
        ],
    }
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        solved = http.post("/api/solve", json=body).json()
        response = http.post("/api/swatches", json={**body, "slicer": "orca"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        with ZipFile(io.BytesIO(response.content)) as archive:
            key = json.loads(archive.read("color-key.json"))
            assert (
                "Do not convert this file again"
                in archive.read("color-key.txt").decode()
            )
            converted = archive.read("chroma-test-swatches-ss_chroma.3mf")
        assert [t["number"] for t in key["tiles"]] == [1, 2, 3]
        assert key["mix_model"] == solved["mix_model"] == "yule-nielsen-n3"
        assert [t["target_hex"] for t in key["tiles"]] == body["targets"]
        for tile, recipe in zip(key["tiles"], solved["recipes"], strict=True):
            assert tile["physical_slots"] == [i + 1 for i in recipe["indices"]]
            assert tile["ratios"] == recipe["ratios"]
            assert tile["predicted_hex"] == recipe["predicted_hex"]
        scene = read_3mf(converted)
        assert not scene["warnings"]
        assert len(scene["meshes"]) == 3
        assert {t["hex"] for t in scene["targets"]} == {
            recipe["predicted_hex"] for recipe in solved["recipes"]
        }
        with ZipFile(io.BytesIO(converted)) as archive:
            assert "Metadata/project_settings.config" not in archive.namelist()
        assert not (tmp_path / "colors.sqlite3").exists()


@pytest.mark.parametrize(
    "targets",
    [[], ["#111111"] * 2, ["#aabbcc", "#AABBCC"], [f"#{i:06X}" for i in range(37)]],
)
def test_swatch_request_rejects_invalid_selection(tmp_path, targets):
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as http:
        response = http.post(
            "/api/swatches",
            json={
                "targets": targets,
                "slicer": "orca",
                "filaments": [{"name": "White", "hex": "#FFFFFF"}],
            },
        )
        assert response.status_code == 422


def test_export_rejects_mix_that_the_slicer_editor_would_change():
    with pytest.raises(ValueError, match="at least 10 percent"):
        convert_3mf(
            swatch_3mf(["#808080"]),
            [{"hex": "#000000"}, {"hex": "#FFFFFF"}],
            [{"indices": [0, 1], "ratios": [0.05, 0.95], "predicted_hex": "#EEEEEE"}],
            ["#808080"],
            target="orca",
        )
