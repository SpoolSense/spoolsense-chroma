"""Plate selection isolates instances and preserves native cutout geometry."""

import io
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from lxml import etree as ET
from test_reader import model, obj, package
from test_writer import profiles  # noqa: F401

from spoolsense_chroma import app, reader, writer
from spoolsense_chroma.plates import plate_options


def multi_plate(subtype="negative_part"):
    resources = obj(ident="1") + obj(ident="2") + obj(ident="3")
    resources += (
        '<object id="10"><components><component objectid="1"/>'
        '<component objectid="3" transform="1 0 0 0 1 0 0 0 1 0.5 0 0"/>'
        '</components></object><object id="20"><components>'
        '<component objectid="2"/></components></object>'
    )
    build = (
        '<item objectid="10" transform="1 0 0 0 1 0 0 0 1 100 50 0"/>'
        '<item objectid="20" transform="1 0 0 0 1 0 0 0 1 400 50 0"/>'
        '<item objectid="10" transform="1 0 0 0 1 0 0 0 1 700 50 0"/>'
    )
    settings = (
        '<config><object id="10"><metadata key="extruder" value="1"/>'
        '<part id="1" subtype="normal_part"/>'
        f'<part id="3" subtype="{subtype}"/></object>'
        '<object id="20"><metadata key="extruder" value="2"/>'
        '<part id="2" subtype="normal_part"/></object>'
    )
    for number, (ident, instance) in enumerate(((10, 1), (20, 0), (10, 0)), 1):
        settings += (
            f'<plate><metadata key="plater_id" value="{number}"/>'
            f'<metadata key="plater_name" value="Test {number}"/>'
            f'<model_instance><metadata key="object_id" value="{ident}"/>'
            f'<metadata key="instance_id" value="{instance}"/>'
            "</model_instance></plate>"
        )
    return package(
        model(resources, build),
        {
            writer.PARTS: settings + "</config>",
            writer.SETTINGS: json.dumps({"filament_colour": ["#FF0000", "#0000FF"]}),
        },
    )


def test_plate_prompt_does_not_parse_meshes(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Plate detection must not load geometry")

    monkeypatch.setattr(reader, "_model", unexpected)
    result = app.preview_model(multi_plate())
    assert result["needs_plate_selection"]
    assert [p["name"] for p in result["plates"]] == ["Test 1", "Test 2", "Test 3"]


@pytest.mark.parametrize(
    ("plate", "color", "x"),
    [(1, "#FF0000", 700), (2, "#0000FF", 400), (3, "#FF0000", 100)],
)
def test_selection_uses_object_and_instance(plate, color, x):
    scene = app.preview_model(multi_plate(), plate)
    assert scene["selected_plate"] == plate
    assert len(scene["meshes"]) == 1
    assert scene["meshes"][0]["vertices"][0][0] == x
    assert [t["hex"] for t in scene["targets"]] == [color]


@pytest.mark.parametrize("target", ["bambu", "orca"])
@pytest.mark.usefixtures("profiles")
def test_export_retains_selected_instance_and_negative_geometry(target):
    data = multi_plate()
    scene = app.preview_model(data, 1)
    result = writer.convert_3mf(
        data,
        [{"hex": "#00FF00"}],
        [{"indices": [0], "ratios": [1.0]}],
        ["#FF0000"],
        scene=scene,
        plate=1,
        target=target,
    )
    with ZipFile(io.BytesIO(result)) as archive:
        config = ET.fromstring(archive.read(writer.PARTS))
        root = ET.fromstring(archive.read("3D/root.model"))
        assert len(config.findall("plate")) == 1
        assert [o.get("id") for o in config.findall("object")] == ["10"]
        assert config.find("object/part[@id='3']").get("subtype") == "negative_part"
        assert (
            config.find("plate/model_instance/metadata[@key='instance_id']").get(
                "value"
            )
            == "0"
        )
        C = reader.C
        assert [o.get("id") for o in root.findall(C + "resources/" + C + "object")] == [
            "1",
            "3",
            "10",
        ]
        items = root.findall(C + "build/" + C + "item")
        assert len(items) == 1 and items[0].get("objectid") == "10"
        assert len(root.findall(".//" + C + "triangle")) == 2
        component = root.find(
            C
            + "resources/"
            + C
            + "object[@id='10']/"
            + C
            + "components/"
            + C
            + "component[@objectid='3']"
        )
        assert component.get("transform") == "1 0 0 0 1 0 0 0 1 0.5 0 0"
    assert reader.read_3mf(result)["targets"][0]["hex"] == "#00FF00"


@pytest.mark.usefixtures("profiles")
def test_modifiers_remain_blocked():
    data = multi_plate("modifier_part")
    scene = app.preview_model(data, 1)
    with pytest.raises(ValueError, match="Cannot convert"):
        writer.convert_3mf(
            data,
            [{"hex": "#FF0000"}],
            [{"indices": [0], "ratios": [1.0]}],
            ["#FF0000"],
            scene=scene,
            plate=1,
        )


@pytest.mark.usefixtures("profiles")
def test_invalid_and_missing_plate_rejected(tmp_path):
    data = multi_plate()
    with TestClient(
        app.create_app(tmp_path / "colors.sqlite3"), base_url="http://localhost"
    ) as http:
        assert http.post("/api/preview", content=data).json()["needs_plate_selection"]
        assert http.post("/api/preview?plate=4", content=data).status_code == 400
        assert http.post("/api/preview?plate=0", content=data).status_code == 422
        settings = {
            "targets": ["#FF0000"],
            "filaments": [{"name": "Red", "hex": "#FF0000"}],
        }
        response = http.post(
            "/api/convert",
            files={"file": ("test.3mf", data)},
            data={"settings": json.dumps(settings)},
        )
        assert response.status_code == 400
        assert "Choose a plate" in response.json()["detail"]
        settings["plate"] = 1
        response = http.post(
            "/api/convert",
            files={"file": ("test.3mf", data)},
            data={"settings": json.dumps(settings)},
        )
        assert response.status_code == 200, response.text
        assert "plate-1" in response.headers["content-disposition"]
        with ZipFile(io.BytesIO(response.content)) as archive:
            assert (
                len(
                    ET.fromstring(archive.read(writer.PARTS)).findall(
                        "plate/model_instance"
                    )
                )
                == 1
            )


def test_empty_and_broken_plate_assignments():
    with pytest.raises(ValueError, match="Invalid 3MF plate metadata"):
        plate_options(b"not a zip")
    data = multi_plate()
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(buffer, "w") as output:
        for name in source.namelist():
            raw = source.read(name)
            if name == writer.PARTS:
                raw = raw.replace(
                    b'key="instance_id" value="1"', b'key="instance_id" value="99"'
                )
            output.writestr(name, raw)
    with pytest.raises(ValueError, match="missing instances"):
        app.preview_model(buffer.getvalue(), 1)


def test_invalid_negative_geometry_is_rejected():
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(multi_plate())) as source, ZipFile(buffer, "w") as output:
        for name in source.namelist():
            raw = source.read(name)
            if name == "3D/root.model":
                root = ET.fromstring(raw)
                C = reader.C
                root.find(
                    C
                    + "resources/"
                    + C
                    + "object[@id='3']/"
                    + C
                    + "mesh/"
                    + C
                    + "triangles/"
                    + C
                    + "triangle"
                ).set("v1", "999")
                raw = ET.tostring(root)
            output.writestr(name, raw)
    with pytest.raises(ValueError, match="missing vertex"):
        app.preview_model(buffer.getvalue(), 1)
