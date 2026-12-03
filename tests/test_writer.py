import io
import json
from zipfile import ZipFile

import pytest
from lxml import etree as ET

from spoolsense_chroma import writer
from spoolsense_chroma.colors import hex_to_lab
from spoolsense_chroma.demo import demo_3mf
from spoolsense_chroma.reader import CORE, read_3mf
from spoolsense_chroma.solver import solve_recipes


@pytest.fixture
def profiles(monkeypatch, tmp_path):
    # Test data models profile inheritance, includes and two extrusion variants.
    # Actual printer configuration comes from the host's Studio installation.
    def preset(kind, name, config):
        folder = tmp_path / kind
        folder.mkdir(exist_ok=True)
        (folder / (name + ".json")).write_text(json.dumps(config))

    preset("machine", writer.MACHINE, {"inherits": "base", "printer_model": "P3C"})
    preset("machine", "base", {"nozzle_diameter": ["0.4"]})
    preset("process", writer.PROCESS, {"layer_height": "0.2"})
    preset(
        "filament", writer.FILAMENT, {"include": ["variants"], "filament_id": "TEST"}
    )
    preset("filament", "variants", {"filament_extruder_variant": ["standard", "flow"]})
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path))


def _convert(data):
    scene = read_3mf(data)
    targets = [t["hex"] for t in scene["targets"]]
    filaments = [{"hex": color} for color in ("#000000", "#FFFFFF", "#FF0000")]
    recipes = solve_recipes(
        [hex_to_lab(t) for t in targets], [hex_to_lab(f["hex"]) for f in filaments]
    )
    return writer.convert_3mf(data, filaments, recipes, targets), recipes


def test_portable_demo_exports_mapped_faces_and_native_recipes(profiles):
    data = demo_3mf()
    converted, recipes = _convert(data)
    with ZipFile(io.BytesIO(converted)) as archive:
        settings = json.loads(archive.read(writer.SETTINGS))
        assert settings["nozzle_diameter"] == ["0.4"]
        assert settings["filament_is_mixed"][:3] == ["0"] * 3
        assert settings["filament_colour"][:3] == ["#000000", "#FFFFFF", "#FF0000"]
        assert settings["print_settings_id"] == writer.PROCESS
        assert settings["enable_mixed_color_sublayer"] == "1"
        for rec in recipes:
            if len(rec["indices"]) == 1:
                continue
            i = settings["filament_colour"].index(rec["predicted_hex"])
            assert settings["filament_is_mixed"][i] == "1"
            assert settings["filament_mixed_components"][i] == ",".join(
                str(n + 1) for n in rec["indices"]
            )
            assert [
                float(r)
                for r in settings["filament_mixed_sublayer_ratios"][i].split(",")
            ] == rec["ratios"]
    scene = read_3mf(converted)
    assert not scene["warnings"]
    actual = {t["hex"]: t["area"] for t in scene["targets"]}
    expected = {}
    for target, recipe in zip(read_3mf(data)["targets"], recipes, strict=True):
        rgb = recipe["predicted_hex"]
        expected[rgb] = expected.get(rgb, 0) + target["area"]
    assert actual == pytest.approx(expected)


def test_native_subdivision_defaults_and_stale_gcode(profiles):
    # Generate a native model with one split triangle and two differently colored leaves.
    src, _ = _convert(demo_3mf())
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(src)) as archive, ZipFile(buffer, "w") as out:
        for name in archive.namelist():
            raw = archive.read(name)
            if name == writer.MODEL:
                model = ET.fromstring(raw)
                for face in model.iter(f"{{{CORE}}}triangle"):
                    face.set("paint_color", "841")
                raw = ET.tostring(model)
            elif name == writer.SETTINGS:
                config = json.loads(raw)
                raw = json.dumps({"filament_colour": config["filament_colour"][:2]})
            elif name == writer.PARTS:
                parts = ET.fromstring(raw)
                for tag in parts.iterfind(".//metadata[@key='extruder']"):
                    tag.set("value", "2")
                raw = ET.tostring(parts)
            out.writestr(name, raw)
        out.writestr("Metadata/plate_1.gcode", b"stale")
    native = buffer.getvalue()
    scene = read_3mf(native)
    assert len(scene["targets"]) == 2 and not scene["warnings"]
    targets = [t["hex"] for t in scene["targets"]]
    recipes = [
        {"indices": [1, 2], "ratios": [0.7, 0.3], "predicted_hex": "#123456"}
        if t == "#000000"
        else {"indices": [0], "ratios": [1]}
        for t in targets
    ]
    converted = writer.convert_3mf(
        native,
        [{"hex": c} for c in ["#FFFFFF", "#333333", "#001122"]],
        recipes,
        targets,
    )
    with ZipFile(io.BytesIO(converted)) as archive:
        assert "Metadata/plate_1.gcode" not in archive.namelist()
        model = ET.fromstring(archive.read(writer.MODEL))
        assert {f.get("paint_color") for f in model.iter(f"{{{CORE}}}triangle")} == {
            "41C1"
        }
        assert {
            t.get("value")
            for t in ET.fromstring(archive.read(writer.PARTS)).iterfind(
                ".//metadata[@key='extruder']"
            )
        } == {"1"}
    areas = {t["hex"]: t["area"] for t in read_3mf(converted)["targets"]}
    source = {t["hex"]: t["area"] for t in scene["targets"]}
    assert areas == pytest.approx(
        {"#123456": source["#000000"], "#FFFFFF": source["#FFFFFF"]}
    )


@pytest.mark.parametrize(
    ("code", "mapped"), [("0", "0"), ("4", "0FC"), ("841", "1C0FC1")]
)
def test_extended_slot_paint(code, mapped):
    assert writer._remap_paint(code, {1: 18, 2: 4}) == mapped


@pytest.mark.parametrize("code", ["F", "8410", "11111"])
def test_invalid_subdivisions_rejected(code):
    with pytest.raises(ValueError):
        writer._remap_paint(code, {1: 1, 2: 2})


def test_missing_profiles(monkeypatch, tmp_path):
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path))
    assert not writer.conversion_profile_available()
    with pytest.raises(ValueError, match="CHROMA_BAMBU_PROFILES"):
        _convert(demo_3mf())


def test_reject_wrong_material_and_stale_target_list(profiles):
    with pytest.raises(ValueError, match="PLA"):
        writer.convert_3mf(
            demo_3mf(),
            [{"hex": "#FFFFFF", "material": "PETG"}],
            [{"indices": [0], "ratios": [1]}],
            ["#FFFFFF"],
        )
    with pytest.raises(ValueError, match="targets differ"):
        writer.convert_3mf(
            demo_3mf(),
            [{"hex": "#FFFFFF"}],
            [{"indices": [0], "ratios": [1]}],
            ["#FFFFFF"],
        )
