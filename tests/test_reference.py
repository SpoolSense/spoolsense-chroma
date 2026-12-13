import io
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.reader import read_3mf
from spoolsense_chroma.reference import (
    REFERENCE_COLORS,
    REFERENCE_FILENAME,
    REFERENCE_TITLE,
    annotate_reference,
    reference_3mf,
)
from spoolsense_chroma.swatches import swatch_3mf


def test_reference_has_fixed_targets_numbers_and_short_towers():
    source = reference_3mf()
    scene = read_3mf(source, simplify=False)
    assert not scene["warnings"]
    assert scene["name"] == REFERENCE_TITLE
    assert len(scene["targets"]) == 16
    assert len(scene["meshes"]) == 18
    assert REFERENCE_COLORS[11] == ("Gray", "#808080")
    assert REFERENCE_COLORS[3:5] == (("Black", "#000000"), ("White", "#FFFFFF"))
    for i, mesh in enumerate(scene["meshes"][:16]):
        name, color = REFERENCE_COLORS[i]
        assert mesh["name"] == f"{i + 1:02d} {name}"
        assert set(mesh["colors"]) == {color}
        assert min(v[2] for v in mesh["vertices"]) == 1.2
        assert max(v[2] for v in mesh["vertices"]) == pytest.approx(7.2)
        row, col = divmod(i, 4)
        assert {v[0] for v in mesh["vertices"]} == {col * 20 + 6, col * 20 + 14}
        assert {v[1] for v in mesh["vertices"]} == {row * 20 + 10, row * 20 + 18}
    base, numbers = scene["meshes"][16:]
    assert base["name"] == "Shared base"
    assert set(base["colors"]) == {"#FFFFFF"}
    assert len(base["vertices"]) == 8
    assert {tuple(v) for v in base["vertices"]} == {
        (x, y, z) for x in (0, 80) for y in (0, 80) for z in (0, 1.2)
    }
    assert numbers["name"] == "Numbers"
    assert set(numbers["colors"]) == {"#000000"}
    assert {v[2] for v in numbers["vertices"]} == {1.2, 1.8}
    # Every cell has a raised label, attached to the base and clear of its tower.
    for row in range(4):
        for col in range(4):
            label_vertices = [
                v
                for v in numbers["vertices"]
                if col * 20 <= v[0] < (col + 1) * 20
                and row * 20 <= v[1] < (row + 1) * 20
            ]
            assert label_vertices
            assert all(row * 20 + 3 <= v[1] <= row * 20 + 7.2 for v in label_vertices)
    # Each component is a closed, consistently wound shell.
    for mesh in scene["meshes"]:
        edges = Counter(
            (face[j], face[(j + 1) % 3]) for face in mesh["triangles"] for j in range(3)
        )
        assert all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items())
    with ZipFile(io.BytesIO(source)) as archive:
        assert not any(n.endswith(".config") for n in archive.namelist())


def test_supplied_reference_file_matches_default_and_only_it_is_annotated():
    folder = Path(__file__).resolve().parents[1] / "examples" / "color-test"
    assert (folder / REFERENCE_FILENAME).read_bytes() == reference_3mf()
    assert (folder / "chroma-cmykw-test-rack.3mf").read_bytes() == reference_3mf()
    scene = annotate_reference(reference_3mf(), read_3mf(reference_3mf()))
    assert [t["hex"] for t in scene["targets"]] == [c for _, c in REFERENCE_COLORS]
    assert scene["reference_test"]["tiles"][11]["number"] == 12
    unrelated = swatch_3mf([c for _, c in REFERENCE_COLORS])
    assert "reference_test" not in annotate_reference(unrelated, read_3mf(unrelated))


@pytest.mark.parametrize("count", [1, 9])
def test_default_reference_converts_using_arbitrary_palette(tmp_path, count):
    colors = [
        "#FA2222",
        "#1020EE",
        "#FDFDFD",
        "#131313",
        "#E7E700",
        "#EE00B0",
        "#0099DD",
        "#40AC50",
        "#808080",
    ][:count]
    with TestClient(create_app(tmp_path / "catalogue.sqlite3", public=True)) as http:
        source = http.get("/api/demo.3mf")
        assert REFERENCE_FILENAME in source.headers["content-disposition"]
        scene = http.get("/api/demo").json()
        assert http.post("/api/preview", content=source.content).json() == scene
        assert http.get("/api/config").json()["max_filaments"] == 16
        body = {
            "targets": [t["hex"] for t in scene["targets"]],
            "filaments": [
                {"name": f"Filament {i + 1}", "hex": c} for i, c in enumerate(colors)
            ],
        }
        solved = http.post("/api/solve", json=body)
        assert solved.status_code == 200
        recipes = solved.json()["recipes"]
        if count == 1:
            assert all(r["indices"] == [0] and r["ratios"] == [1] for r in recipes)
        else:
            assert recipes[11]["indices"] == [8]
            assert recipes[11]["ratios"] == [1]
        converted = http.post(
            "/api/convert",
            files={"file": (REFERENCE_FILENAME, source.content)},
            data={"settings": json.dumps({**body, "slicer": "orca"})},
        )
        assert converted.status_code == 200, converted.text
        result = read_3mf(converted.content)
        assert not result["warnings"]
        assert len(result["meshes"]) == 18
        # Portable export centers the whole assembly on the target bed.
        offset = result["meshes"][16]["vertices"][0]
        assert offset[2] == 0
        for original, exported in zip(scene["meshes"], result["meshes"], strict=True):
            assert exported["triangles"] == original["triangles"]
            for before, after in zip(
                original["vertices"], exported["vertices"], strict=True
            ):
                assert after == pytest.approx(
                    [v + d for v, d in zip(before, offset, strict=True)]
                )
        assert {t["hex"] for t in result["targets"]} == {
            r["predicted_hex"] for r in recipes
        }
