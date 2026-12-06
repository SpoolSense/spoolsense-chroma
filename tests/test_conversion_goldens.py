import json
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from spoolsense_chroma.reader import read_3mf
from spoolsense_chroma.writer import convert_3mf

FIXTURES = Path(__file__).parent / "fixtures" / "conversion"
MODEL = "3D/3dmodel.model"
PART_MODEL = "3D/Objects/cubes.model"
SETTINGS = "Metadata/project_settings.config"
ASSIGNMENTS = "Metadata/model_settings.config"
CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
PRODUCTION_PATH = (
    "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
)
PHYSICAL = [{"hex": rgb} for rgb in ("#EFE3CF", "#164B7A", "#A0322D")]
RECIPES = {
    "#E33D41": {"indices": [2], "ratios": [1]},
    "#5E75B8": {
        "indices": [2, 0, 1],
        "ratios": [0.41, 0.31, 0.28],
        "predicted_hex": "#7654A0",
    },
    "#F4C34A": {
        "indices": [1, 0],
        "ratios": [0.65, 0.35],
        "predicted_hex": "#9E9A60",
    },
    "#6C4DCA": {
        "indices": [0, 1, 2],
        "ratios": [0.31, 0.28, 0.41],
        "predicted_hex": "#7654A0",
    },
}
OUTPUT_COLORS = {
    "#E33D41": "#A0322D",
    "#5E75B8": "#7654A0",
    "#F4C34A": "#9E9A60",
    "#6C4DCA": "#7654A0",
}


@pytest.fixture
def synthetic_profiles(tmp_path, monkeypatch):
    profiles = {
        "machine/Bambu Lab P3C 0.4 nozzle": {
            "inherits": "Fixture machine",
            "printer_model": "P3C",
        },
        "machine/Fixture machine": {"nozzle_diameter": ["0.4"]},
        "process/0.20mm Standard @BBL P3C": {"layer_height": "0.2"},
        "filament/Generic PLA @BBL P3C": {
            "include": ["Fixture variants"],
            "filament_id": "FIXTURE-PLA",
            "filament_type": ["PLA", "PLA"],
        },
        "filament/Fixture variants": {
            "filament_extruder_variant": ["standard", "flow"],
        },
    }
    for name, config in profiles.items():
        path = tmp_path / (name + ".json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path))


def _golden(name):
    return json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


def _metadata(node):
    return {
        meta.attrib["key"]: meta.attrib["value"] for meta in node.findall("metadata")
    }


def _model_assignment(archive, root):
    model_settings = ET.fromstring(archive.read(ASSIGNMENTS))
    assembly = model_settings.find("object")
    component_path = f"{CORE}resources/{CORE}object/{CORE}components/{CORE}component"
    part_model = ET.fromstring(archive.read(PART_MODEL))
    paint = {}
    for obj in part_model.findall(f"{CORE}resources/{CORE}object"):
        faces = obj.findall(f"{CORE}mesh/{CORE}triangles/{CORE}triangle")
        paint[obj.attrib["id"]] = {
            str(index): face.attrib["paint_color"]
            for index, face in enumerate(faces)
            if "paint_color" in face.attrib
        }
    return {
        "build": root.find(f"{CORE}build/{CORE}item").attrib,
        "components": [
            {
                "path" if key == PRODUCTION_PATH else key: value
                for key, value in node.attrib.items()
            }
            for node in root.findall(component_path)
        ],
        "assembly": assembly.attrib | _metadata(assembly),
        "parts": [part.attrib | _metadata(part) for part in assembly.findall("part")],
        "instance": _metadata(model_settings.find("plate/model_instance")),
        "placement": model_settings.find("assemble/assemble_item").attrib,
        "paint": paint,
    }


def _orca_metadata(root):
    metadata = {
        node.attrib["name"]: node.text for node in root.findall(f"{CORE}metadata")
    }
    metadata["orca_published_keys"] = json.loads(metadata["orca_published_keys"])
    metadata["orca_published_material_keys"] = json.loads(
        metadata["orca_published_material_keys"]
    )
    lines = metadata["orca_published_config"].splitlines()
    options = dict(line.split(" = ", 1) for line in lines)
    assert len(options) == len(lines), "Duplicate Orca published settings"
    metadata["orca_published_config"] = options
    return metadata


@pytest.mark.parametrize("target", ["bambu", "orca"])
def test_converted_cube_project_matches_golden(target, synthetic_profiles):
    data = (FIXTURES / "painted-cubes.3mf").read_bytes()
    source = read_3mf(data, simplify=False)
    assert source["warnings"] == []
    assert source["targets"] == [
        {"hex": "#F4C34A", "area": 22.0, "triangle_count": 11},
        {"hex": "#E33D41", "area": 21.0, "triangle_count": 11},
        {"hex": "#5E75B8", "area": 3.0, "triangle_count": 2},
        {"hex": "#6C4DCA", "area": 2.0, "triangle_count": 1},
    ]
    output = convert_3mf(
        data, PHYSICAL, list(RECIPES.values()), list(RECIPES), target=target
    )

    with ZipFile(BytesIO(output)) as archive:
        expected_members = [
            "[Content_Types].xml",
            "_rels/.rels",
            MODEL,
            "3D/_rels/3dmodel.model.rels",
            PART_MODEL,
            ASSIGNMENTS,
        ]
        if target == "bambu":
            expected_members.append(SETTINGS)
        assert sorted(archive.namelist()) == sorted(expected_members)
        root = ET.fromstring(archive.read(MODEL))
        assert _model_assignment(archive, root) == _golden("model")
        if target == "bambu":
            assert json.loads(archive.read(SETTINGS)) == _golden("bambu-settings")
            assert root.findtext(f"{CORE}metadata[@name='Application']") == (
                "BambuStudio-02.09.02.62"
            )
        else:
            assert _orca_metadata(root) == _golden("orca-published")

    result = read_3mf(output, simplify=False)
    assert result["warnings"] == []
    assert result["targets"] == [
        {"hex": "#9E9A60", "area": 22.0, "triangle_count": 11},
        {"hex": "#A0322D", "area": 21.0, "triangle_count": 11},
        {"hex": "#7654A0", "area": 5.0, "triangle_count": 3},
    ]
    for before, after in zip(source["meshes"], result["meshes"], strict=True):
        assert after["name"] == before["name"]
        assert after["vertices"] == before["vertices"]
        assert after["triangles"] == before["triangles"]
        assert after["colors"] == [
            OUTPUT_COLORS[hex_value] for hex_value in before["colors"]
        ]
