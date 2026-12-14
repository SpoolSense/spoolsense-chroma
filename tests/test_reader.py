"""Reader regression cases use only generated, local packages."""

import json
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from spoolsense_chroma import reader
from spoolsense_chroma.demo import demo_3mf
from spoolsense_chroma.reader import (
    CORE,
    MATERIAL,
    MODEL_REL,
    PRODUCTION,
    RELATIONSHIPS,
    read_3mf,
)


def model(resources, items='<item objectid="1"/>', unit="millimeter"):
    return (
        f'<model xmlns="{CORE}" xmlns:p="{PRODUCTION}" xmlns:m="{MATERIAL}" unit="{unit}">'
        f"<resources>{resources}</resources><build>{items}</build></model>"
    )


def obj(attrs="", face="", ident="1"):
    return (
        f'<object id="{ident}" {attrs}><mesh><vertices>'
        '<vertex x="0" y="0" z="0"/><vertex x="2" y="0" z="0"/><vertex x="0" y="2" z="0"/>'
        f'</vertices><triangles><triangle v1="0" v2="1" v3="2" {face}/></triangles></mesh></object>'
    )


def package(root, extras=None):
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{RELATIONSHIPS}">'
            f'<Relationship Type="{MODEL_REL}" Target="/3D/root.model"/></Relationships>',
        )
        archive.writestr("3D/root.model", root)
        for path, data in (extras or {}).items():
            archive.writestr(path, data)
    return buffer.getvalue()


@pytest.mark.parametrize("published", [False, True])
@pytest.mark.parametrize("extra", [0, 1])
def test_source_palette_limit_is_independent_of_physical_slots(published, extra):
    colors = ["#112233"] * (reader.MAX_SOURCE_PALETTE + extra)
    root = model(obj(face='paint_color="0"'))
    extras = {}
    if published:
        root = root.replace("<resources>", '<metadata name="orca_published">1</metadata>'
                            '<metadata name="orca_published_config">filament_colour = '
                            + ";".join(colors) + '</metadata><resources>')
    else:
        extras["Metadata/project_settings.config"] = json.dumps({"filament_colour": colors})
    if extra:
        with pytest.raises(ValueError, match="Source filament palette exceeds"):
            read_3mf(package(root, extras))
    else:
        scene = read_3mf(package(root, extras))
        assert len(scene["meshes"]) == 1


def test_demo_title_target_counts_and_planar_bounds():
    scene = read_3mf(demo_3mf())
    assert demo_3mf() == demo_3mf()
    assert scene["name"] == "Orbital Scout"
    assert scene["warnings"] == []
    assert len(scene["targets"]) == 5
    assert sum(t["triangle_count"] for t in scene["targets"]) == 1356
    assert all(t["area"] > 0 for t in scene["targets"])
    assert min(p[2] for mesh in scene["meshes"] for p in mesh["vertices"]) == 0
    assert all(len(m["triangles"]) == len(m["colors"]) for m in scene["meshes"])


def test_external_instances_compose_row_transforms_and_document_units():
    palette = '<basematerials id="2"><base name="pink" displaycolor="#Fe03b2FF"/></basematerials>'
    external = model(palette + obj('pid="2" pindex="0"'), "", unit="inch")
    group = (
        '<object id="8"><components><component objectid="1" p:path="part.model" '
        'transform="0 1 0 -1 0 0 0 0 1 1 2 0"/></components></object>'
    )
    root = model(
        group,
        '<item objectid="8" transform="2 0 0 0 2 0 0 0 2 3 0 0"/><item objectid="8"/>',
        unit="centimeter",
    )
    scene = read_3mf(package(root, {"3D/part.model": external}))
    assert scene["warnings"] == []
    assert scene["meshes"][0]["vertices"] == [
        [50, 40, 0],
        [50, 141.6, 0],
        [-51.6, 40, 0],
    ]
    assert scene["targets"] == [
        {
            "hex": "#FE03B2",
            "triangle_count": 2,
            "area": pytest.approx(5 * 0.5 * 50.8**2),
        }
    ]


def test_vertex_color_uses_first_corner_with_warning():
    palette = '<m:colorgroup id="2"><m:color color="#00F0A0"/><m:color color="#FF0000"/></m:colorgroup>'
    scene = read_3mf(
        package(model(palette + obj('pid="2" pindex="1"', 'p1="0" p2="1" p3="0"')))
    )
    assert scene["targets"] == [{"hex": "#00F0A0", "triangle_count": 1, "area": 2.0}]
    assert any("gradients" in warning for warning in scene["warnings"])


def native(face, slot="3"):
    settings = (
        '<config><object id="7"><metadata key="extruder" value="2"/>'
        f'<part id="1" subtype="normal_part"><metadata key="extruder" value="{slot}"/>'
        "</part></object></config>"
    )
    root = model(
        obj(face=face) + '<object id="7"><components><component objectid="1"/>'
        "</components></object>",
        '<item objectid="7"/>',
    )
    return package(
        root,
        {
            "Metadata/project_settings.config": json.dumps(
                {"filament_colour": ["#000000", "#EE0000", "#FFFFFF"]}
            ),
            "Metadata/model_settings.config": settings,
        },
    )


@pytest.mark.parametrize(("slot", "expected"), [("0", "#EE0000"), ("3", "#FFFFFF")])
def test_part_assignment_and_inheritance(slot, expected):
    assert read_3mf(native("", slot))["targets"][0]["hex"] == expected


@pytest.mark.parametrize(
    ("paint", "expected"),
    [
        ("4", {"#000000": 2}),
        ("0C", {"#FFFFFF": 2}),
        ("481", {"#000000": 1, "#EE0000": 1}),
        ("4882", {"#000000": 0.5, "#EE0000": 1.5}),
        ("40883", {"#000000": 0.5, "#FFFFFF": 0.5, "#EE0000": 1}),
        ("84818A", {"#000000": 0.25, "#EE0000": 1.75}),
    ],
)
def test_recursive_paint_leaves_partition_surface(paint, expected):
    scene = read_3mf(native(f'paint_color="{paint}"'))
    assert scene["warnings"] == []
    assert {t["hex"]: t["area"] for t in scene["targets"]} == expected


def test_split_paint_uses_correct_side_and_child_order():
    scene = read_3mf(native('paint_color="485"'))
    mesh = scene["meshes"][0]
    painted = {
        color: [mesh["vertices"][i] for i in triangle]
        for color, triangle in zip(mesh["colors"], mesh["triangles"], strict=True)
    }
    assert painted["#EE0000"] == [[0, 1, 0], [0, 0, 0], [2, 0, 0]]
    assert painted["#000000"] == [[2, 0, 0], [0, 2, 0], [0, 1, 0]]


@pytest.mark.parametrize("paint", ["_", "1", "D", "43", "4444"])
def test_bad_paint_never_creates_targets(paint):
    scene = read_3mf(native(f'paint_color="{paint}"'))
    assert scene["targets"] == []
    assert scene["meshes"][0]["colors"] == [reader.UNASSIGNED]
    assert any("paint" in w for w in scene["warnings"])


def test_empty_assignments_have_no_targets():
    scene = read_3mf(package(model(obj())))
    assert scene["meshes"][0]["colors"] == [reader.UNASSIGNED]
    assert not scene["targets"]
    assert scene["warnings"]


def test_preview_simplification_keeps_full_resolution_areas(monkeypatch):
    original = read_3mf(demo_3mf(), simplify=False)
    monkeypatch.setattr(reader, "PREVIEW_TRIANGLES", 90)
    scene = read_3mf(demo_3mf())
    assert scene["targets"] == original["targets"]
    assert sum(len(m["triangles"]) for m in scene["meshes"]) < 170
    assert any("simplified" in w for w in scene["warnings"])


@pytest.mark.parametrize(
    "data",
    [
        b"wrong",
        package(model(obj()).replace('v3="2"', 'v3="-1"')),
        package(model(obj()).replace('x="2"', 'x="NaN"')),
        package("<!DOCTYPE model>" + model(obj())),
        package(
            model(
                '<object id="1"><components><component objectid="1"/></components></object>'
            )
        ),
        package(model(obj()), {"%2e%2e/model": ""}),
        package(model(obj()), {"3D/%72oot.model": ""}),
        package(
            model(
                '<object id="1"><components><component objectid="1" p:path="../part.model"/>'
                "</components></object>"
            )
        ),
        package(model(obj(), '<item objectid="1" transform="1 2"/>')),
        package(model(obj()), {"Metadata/project_settings.config": "[]"}),
        package(
            model(obj()).replace(
                "<resources>", "<x>" * 300 + "</x>" * 300 + "<resources>"
            )
        ),
    ],
)
def test_invalid_input_raises_value_error(data):
    with pytest.raises(ValueError):
        read_3mf(data)


def test_limits_apply_to_geometry_after_instancing(monkeypatch):
    monkeypatch.setattr(reader, "MAX_TRIANGLES", 1)
    with pytest.raises(ValueError, match="mesh limit"):
        read_3mf(package(model(obj(), '<item objectid="1"/><item objectid="1"/>')))
