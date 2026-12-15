import io
import json
from zipfile import ZipFile

import pytest
from lxml import etree as ET

from spoolsense_chroma import writer
from spoolsense_chroma.colors import hex_to_lab
from spoolsense_chroma.demo import demo_3mf
from spoolsense_chroma.limits import MAX_FILAMENTS
from spoolsense_chroma.reader import CORE, MAX_SOURCE_PALETTE, read_3mf
from spoolsense_chroma.solver import solve_recipes
from spoolsense_chroma.swatches import swatch_3mf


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


def _convert(data, target="bambu"):
    scene = read_3mf(data)
    targets = [t["hex"] for t in scene["targets"]]
    filaments = [{"hex": color} for color in ("#000000", "#FFFFFF", "#FF0000")]
    recipes = solve_recipes(
        [hex_to_lab(t) for t in targets], [hex_to_lab(f["hex"]) for f in filaments]
    )
    return writer.convert_3mf(data, filaments, recipes, targets, target=target), recipes


@pytest.mark.parametrize("extra", [0, 1])
def test_native_source_palette_bound_before_mapping_even_with_supplied_scene(profiles, extra):
    portable = demo_3mf()
    targets = [t["hex"] for t in read_3mf(portable)["targets"]]
    original = writer.convert_3mf(
        portable, [{"hex": "#FFFFFF"}],
        [{"indices": [0], "ratios": [1]} for _ in targets], targets,
    )
    scene = read_3mf(original)
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(original)) as source, ZipFile(buffer, "w") as output:
        for name in source.namelist():
            raw = source.read(name)
            if name == writer.SETTINGS:
                settings = json.loads(raw)
                colors = settings["filament_colour"]
                colors.extend([colors[0]] * (MAX_SOURCE_PALETTE + extra - len(colors)))
                raw = json.dumps(settings)
            output.writestr(name, raw)
    targets = [t["hex"] for t in scene["targets"]]
    args = (buffer.getvalue(), [{"hex": "#FFFFFF"}],
            [{"indices": [0], "ratios": [1]} for _ in targets], targets)
    if extra:
        with pytest.raises(ValueError, match="Source filament palette exceeds"):
            writer.convert_3mf(*args, scene=scene, target="orca")
    else:
        assert read_3mf(writer.convert_3mf(*args, scene=scene, target="orca"))["meshes"]


@pytest.mark.parametrize("target", ["bambu", "orca"])
@pytest.mark.parametrize("axis", ["x", "y", "z"])
def test_portable_export_ignores_unused_extreme_vertices(profiles, target, axis):
    original = demo_3mf()
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(original)) as source, ZipFile(buffer, "w") as output:
        for name in source.namelist():
            raw = source.read(name)
            if name.endswith(".model"):
                root = ET.fromstring(raw)
                for mesh in root.iter(f"{{{CORE}}}mesh"):
                    vertices = mesh.find(f"{{{CORE}}}vertices")
                    extreme = {"x": "0", "y": "0", "z": "0", axis: "-600"}
                    vertices.insert(0, ET.Element(f"{{{CORE}}}vertex", extreme))
                    ET.SubElement(vertices, f"{{{CORE}}}vertex", {**extreme, axis: "600"})
                    for face in mesh.iter(f"{{{CORE}}}triangle"):
                        for field in ("v1", "v2", "v3"):
                            face.set(field, str(int(face.get(field)) + 1))
                raw = ET.tostring(root)
            output.writestr(name, raw)
    before, _ = _convert(original, target)
    after, _ = _convert(buffer.getvalue(), target)
    expected, actual = read_3mf(before), read_3mf(after)
    assert actual["meshes"] == expected["meshes"]
    assert actual["targets"] == expected["targets"]
    with ZipFile(io.BytesIO(before)) as a, ZipFile(io.BytesIO(after)) as b:
        assert a.read(writer.MODEL) == b.read(writer.MODEL)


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


@pytest.mark.parametrize("target", ["bambu", "orca"])
@pytest.mark.parametrize(
    ("count", "paint"),
    [(9, {"6C", "7C", "8C"}), (MAX_FILAMENTS, {"DC", "EC", "0FC"})],
)
def test_high_physical_slots_and_mixes_survive_native_reexport(
    profiles, target, count, paint
):
    data = demo_3mf()
    source = read_3mf(data)["targets"]
    targets = [t["hex"] for t in source]
    palette = [f"#{i:02X}0000" for i in range(count)]
    filaments = [{"hex": color} for color in palette]
    recipes = [
        {"indices": [count - 1], "ratios": [1]},
        {"indices": [0, count - 1], "ratios": [0.2, 0.8], "predicted_hex": "#123456"},
        {
            "indices": [count - 2, count - 1],
            "ratios": [0.4, 0.6],
            "predicted_hex": "#654321",
        },
        {"indices": [0], "ratios": [1]},
        {"indices": [1], "ratios": [1]},
    ]
    predicted = [palette[-1], "#123456", "#654321", *palette[:2]]
    expected_areas = {
        color: original["area"]
        for color, original in zip(predicted, source, strict=True)
    }

    for _ in range(2):
        converted = writer.convert_3mf(data, filaments, recipes, targets, target=target)
        with ZipFile(io.BytesIO(converted)) as archive:
            model = ET.fromstring(archive.read(writer.MODEL))
            assert {
                face.get("paint_color") for face in model.iter(f"{{{CORE}}}triangle")
            } == (paint | {"4", "8"})
            if target == "bambu":
                settings = json.loads(archive.read(writer.SETTINGS))
                colors = settings["filament_colour"]
                components = settings["filament_mixed_components"]
                ratios = settings["filament_mixed_sublayer_ratios"]
            else:
                metadata = model.find(
                    f"{{{CORE}}}metadata[@name='orca_published_config']"
                )
                settings = dict(
                    line.split(" = ", 1) for line in metadata.text.splitlines()
                )
                colors = settings["filament_colour"].split(";")
                components = settings["filament_mixed_components"].split(";")
                ratios = settings["filament_mixed_sublayer_ratios"].split(";")
            assert colors == [*palette, *predicted[1:3]]
            assert components == [""] * count + [f"1,{count}", f"{count - 1},{count}"]
            assert ratios == [""] * count + ["0.2,0.8", "0.4,0.6"]

        scene = read_3mf(converted)
        assert not scene["warnings"]
        assert {t["hex"]: t["area"] for t in scene["targets"]} == pytest.approx(
            expected_areas
        )
        data, targets = converted, predicted


@pytest.mark.parametrize(
    ("target", "mix_count", "error"),
    [
        ("bambu", 65, "64 mixed filament slots"),
        ("orca", 16, None),
        ("orca", 17, "32 total filament slots"),
    ],
)
def test_export_respects_slicer_slot_limits(target, mix_count, error):
    filaments = [{"hex": "#000000"}, {"hex": "#FFFFFF"}] * (MAX_FILAMENTS // 2)
    targets = [f"#{index:06X}" for index in range(mix_count)]
    recipes = [
        {
            "indices": [0, 1],
            "ratios": [first_percent / 100, (100 - first_percent) / 100],
            "predicted_hex": color,
        }
        for first_percent, color in enumerate(targets, start=10)
    ]
    data = swatch_3mf(targets) if target == "orca" else demo_3mf()
    if error:
        with pytest.raises(ValueError, match=error):
            writer.convert_3mf(data, filaments, recipes, targets, target=target)
        return

    converted = writer.convert_3mf(data, filaments, recipes, targets, target=target)
    scene = read_3mf(converted)
    assert not scene["warnings"]
    assert {t["hex"] for t in scene["targets"]} == set(targets)
    with ZipFile(io.BytesIO(converted)) as archive:
        model = ET.fromstring(archive.read(writer.MODEL))
        assert any(
            face.get("paint_color") == "EFC"
            for face in model.iter(f"{{{CORE}}}triangle")
        )


@pytest.mark.parametrize("target", ["bambu", "orca"])
def test_native_subdivision_defaults_and_stale_gcode(profiles, target):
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
        target=target,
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


@pytest.mark.parametrize("target", ["bambu", "orca"])
@pytest.mark.parametrize("default", [1, 3])
def test_fully_painted_native_unused_defaults(profiles, target, default):
    original, _ = _convert(demo_3mf())
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(original)) as source, ZipFile(buffer, "w") as output:
        for name in source.namelist():
            raw = source.read(name)
            if name == writer.MODEL:
                root = ET.fromstring(raw)
                for face in root.iter(f"{{{CORE}}}triangle"):
                    face.set("paint_color", writer._leaf(2))
                raw = ET.tostring(root)
            elif name == writer.SETTINGS:
                raw = json.dumps({"filament_colour": ["#FF0000", "#0000FF"]})
            elif name == writer.PARTS:
                root = ET.fromstring(raw)
                for item in root.iterfind(".//metadata[@key='extruder']"):
                    item.set("value", str(default))
                raw = ET.tostring(root)
            output.writestr(name, raw)
    data = buffer.getvalue()
    scene = read_3mf(data)
    assert [row["hex"] for row in scene["targets"]] == ["#0000FF"]
    args = (data, [{"hex": "#00FF00"}], [{"indices": [0], "ratios": [1]}], ["#0000FF"])
    if default == 3:
        with pytest.raises(ValueError, match="unmapped filament"):
            writer.convert_3mf(*args, target=target)
        return
    result = read_3mf(writer.convert_3mf(*args, target=target))
    assert [row["hex"] for row in result["targets"]] == ["#00FF00"]
    assert result["targets"][0]["area"] == pytest.approx(scene["targets"][0]["area"])
    assert [mesh["triangles"] for mesh in result["meshes"]] == [mesh["triangles"] for mesh in scene["meshes"]]
    assert [mesh["vertices"] for mesh in result["meshes"]] == [mesh["vertices"] for mesh in scene["meshes"]]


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


def test_published_project_keeps_recipes_without_machine_settings(profiles):
    portable = demo_3mf()
    source_colors = [t["hex"] for t in read_3mf(portable)["targets"]]
    native = writer.convert_3mf(
        portable,
        [{"hex": color} for color in source_colors],
        [{"indices": [i], "ratios": [1]} for i in range(len(source_colors))],
        source_colors,
    )
    for data in (portable, native):
        converted, recipes = _convert(data, "orca")
        with ZipFile(io.BytesIO(converted)) as archive:
            assert set(archive.namelist()) == {
                writer.MODEL,
                writer.PARTS,
                "_rels/.rels",
                "[Content_Types].xml",
            }
            root = ET.fromstring(archive.read(writer.MODEL))
            metadata = {
                e.get("name"): e.text for e in root.findall(f"{{{CORE}}}metadata")
            }
            assert set(metadata) == {
                "orca_published",
                "orca_published_config",
                "orca_published_keys",
                "orca_published_material_keys",
            }
            assert metadata["orca_published"] == "1"
            assert json.loads(metadata["orca_published_keys"]) == [
                "enable_mixed_color_sublayer"
            ]
            payload = dict(
                line.split(" = ", 1)
                for line in metadata["orca_published_config"].splitlines()
            )
            materials = json.loads(metadata["orca_published_material_keys"])
            flags = payload["filament_is_mixed"].split(",")
            colors = payload["filament_colour"].split(";")
            assert colors[:3] == ["#000000", "#FFFFFF", "#FF0000"]
            assert flags == ["0"] * 3 + ["1"] * (len(colors) - 3)
            assert [row["slot"] for row in materials] == list(range(len(colors)))
            assert [row["color"] for row in materials] == colors
            assert all(row["publish_color"] for row in materials)
            assert all(
                row["publish_type"] and row["type"] == "PLA" and not row["keys"]
                for row in materials[:3]
            )
            mixed_keys = {
                "filament_is_mixed",
                "filament_mixed_components",
                "filament_mixed_sublayer_ratios",
                "filament_mixed_gradient",
                "filament_mixed_gradient_per_part",
                "filament_mixed_gradient_range",
                "filament_mixed_gradient_curve",
            }
            assert all(set(row["keys"]) == mixed_keys for row in materials[3:])
            assert payload["enable_mixed_color_sublayer"] == "1"
            assert set(payload) == mixed_keys | {
                "enable_mixed_color_sublayer",
                "filament_colour",
            }
            for recipe in recipes:
                if len(recipe["indices"]) > 1:
                    slot = colors.index(recipe["predicted_hex"])
                    assert payload["filament_mixed_components"].split(";")[
                        slot
                    ] == ",".join(str(i + 1) for i in recipe["indices"])
                    assert list(
                        map(
                            float,
                            payload["filament_mixed_sublayer_ratios"]
                            .split(";")[slot]
                            .split(","),
                        )
                    ) == pytest.approx(recipe["ratios"])
        scene = read_3mf(converted)
        assert not scene["warnings"]
        expected = {}
        for target, recipe in zip(read_3mf(data)["targets"], recipes, strict=True):
            color = recipe["predicted_hex"]
            expected[color] = expected.get(color, 0) + target["area"]
        assert {t["hex"]: t["area"] for t in scene["targets"]} == pytest.approx(
            expected
        )
        # Published files can also be re-uploaded as native-painted input.
        republished, _ = _convert(converted, "orca")
        assert not read_3mf(republished)["warnings"]


def test_published_export_needs_no_profiles(monkeypatch, tmp_path):
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path / "missing"))
    assert not writer.conversion_profile_available("bambu")
    assert writer.conversion_profile_available("orca")
    _convert(demo_3mf(), "orca")


@pytest.mark.parametrize("variable", ["ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"])
def test_windows_stock_profiles_are_detected(profiles, monkeypatch, tmp_path, variable):
    import shutil

    install = tmp_path / "installed"
    root = install / "Bambu Studio" / "resources" / "profiles" / "BBL"
    for kind in ("machine", "process", "filament"):
        shutil.copytree(tmp_path / kind, root / kind)
    monkeypatch.delenv("CHROMA_BAMBU_PROFILES")
    monkeypatch.setattr(writer.sys, "platform", "win32")
    for key in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(variable, str(install))
    assert writer._profile_root() == root
    assert writer.conversion_profile_available()
    _convert(demo_3mf())


def test_profile_detection_skips_incomplete_installation(profiles, monkeypatch, tmp_path):
    monkeypatch.delenv("CHROMA_BAMBU_PROFILES")
    monkeypatch.setattr(writer, "_profile_candidates", lambda: [tmp_path / "missing", tmp_path])
    assert writer._profile_root() == tmp_path


def test_explicit_profile_override_does_not_fall_back(profiles, monkeypatch, tmp_path):
    monkeypatch.setattr(writer, "_profile_candidates", lambda: [tmp_path])
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path / "missing"))
    assert not writer.conversion_profile_available()
