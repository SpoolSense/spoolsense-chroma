"""An original five-color faceted rocket, packaged as a portable core 3MF."""

import io
import math
import xml.etree.ElementTree as ET
from functools import lru_cache
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .reader import CORE, MODEL_REL, RELATIONSHIPS


@lru_cache(maxsize=1)
def demo_3mf() -> bytes:
    model = ET.Element(
        "model", {"xmlns": CORE, "unit": "millimeter", "xml:lang": "en-US"}
    )
    ET.SubElement(model, "metadata", name="Title").text = "Orbital Scout"
    resources = ET.SubElement(model, "resources")
    colors = ET.SubElement(resources, "basematerials", id="1")
    for name, rgb in [
        ("Porcelain", "#F6EBCF"),
        ("Vermilion", "#EC583F"),
        ("Brass", "#F1B54C"),
        ("Glass", "#53C8CA"),
        ("Graphite", "#304458"),
    ]:
        ET.SubElement(colors, "base", name=name, displaycolor=rgb + "FF")
    mesh_ids = []

    def add_mesh(name, points, faces):
        ident = str(len(resources) + 1)
        obj = ET.SubElement(
            resources, "object", id=ident, name=name, type="model", pid="1", pindex="0"
        )
        mesh = ET.SubElement(obj, "mesh")
        verts = ET.SubElement(mesh, "vertices")
        for x, y, z in points:
            ET.SubElement(verts, "vertex", x=f"{x:.5f}", y=f"{y:.5f}", z=f"{z:.5f}")
        tris = ET.SubElement(mesh, "triangles")
        for a, b, c, color in faces:
            ET.SubElement(
                tris,
                "triangle",
                v1=str(a),
                v2=str(b),
                v3=str(c),
                pid="1",
                p1=str(color),
            )
        mesh_ids.append(ident)

    # Revolve a profile of (height, radius, outgoing band color), closing both ends.
    def lathe(name, rings, sides, orient):
        points = [
            orient(
                r * math.cos(math.tau * i / sides),
                r * math.sin(math.tau * i / sides),
                h,
            )
            for h, r, _ in rings
            for i in range(sides)
        ]
        faces = []
        for j, (_, _, color) in enumerate(rings[:-1]):
            for i in range(sides):
                a = j * sides + i
                b = j * sides + (i + 1) % sides
                faces.extend(
                    [(a, b, b + sides, color), (a, b + sides, a + sides, color)]
                )
        last = (len(rings) - 1) * sides
        for i in range(1, sides - 1):
            faces.extend(
                [
                    (0, i + 1, i, rings[0][2]),
                    (last, last + i, last + i + 1, rings[-1][2]),
                ]
            )
        add_mesh(name, points, faces)

    lathe(
        "Hull",
        [
            (2, 8, 4),
            (6, 7, 2),
            (8, 9, 4),
            (11, 10, 0),
            (18, 12.5, 1),
            (21.5, 13.4, 2),
            (22.5, 13.6, 0),
            (35, 15, 0),
            (46, 14.3, 0),
            (54, 12, 2),
            (55.3, 11.6, 1),
            (63, 8.2, 1),
            (71, 2.2, 1),
            (72.5, 0.6, 1),
        ],
        24,
        lambda x, y, z: (x, y, z),
    )
    for i in range(4):
        angle = math.tau * i / 4
        co, si = math.cos(angle), math.sin(angle)
        outline = [(8, 17), (21, 0), (24, 0), (23, 11), (12.5, 31)]
        points = [
            (r * co - t * si, r * si + t * co, z)
            for t in (-1.4, 1.4)
            for r, z in outline
        ]
        n = len(outline)
        faces = []
        for k in range(1, n - 1):
            faces.extend([(0, k, k + 1, 1), (n, n + k + 1, n + k, 1)])
        for k in range(n):
            j = (k + 1) % n
            faces.extend([(k, k + n, j + n, 1), (k, j + n, j, 1)])
        add_mesh(f"Landing fin {i + 1}", points, faces)
    for i in range(4):
        angle = math.tau * (i + 0.5) / 4
        co, si = math.cos(angle), math.sin(angle)

        def window(x, y, h, co=co, si=si):
            return (co * h - si * x, si * h + co * x, 39.5 + y)

        lathe(
            f"Porthole {i + 1}",
            [
                (12.7, 6.7, 4),
                (15.1, 6.6, 2),
                (15.8, 6, 2),
                (16, 4.8, 3),
                (16.8, 4.2, 3),
            ],
            16,
            window,
        )

    assembly_id = str(len(resources) + 1)
    assembly = ET.SubElement(
        resources, "object", id=assembly_id, name="Orbital Scout", type="model"
    )
    components = ET.SubElement(assembly, "components")
    for mesh_id in mesh_ids:
        ET.SubElement(components, "component", objectid=mesh_id)
    ET.SubElement(ET.SubElement(model, "build"), "item", objectid=assembly_id)

    rels = ET.Element("Relationships", xmlns=RELATIONSHIPS)
    ET.SubElement(
        rels, "Relationship", Target="/3D/3dmodel.model", Id="rel1", Type=MODEL_REL
    )
    types = ET.Element(
        "Types", xmlns="http://schemas.openxmlformats.org/package/2006/content-types"
    )
    ET.SubElement(
        types,
        "Default",
        Extension="model",
        ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
    )
    ET.SubElement(
        types,
        "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for path, root in [
            ("[Content_Types].xml", types),
            ("_rels/.rels", rels),
            ("3D/3dmodel.model", model),
        ]:
            archive.writestr(
                ZipInfo(path),
                ET.tostring(root, encoding="utf-8", xml_declaration=True),
                compress_type=ZIP_DEFLATED,
            )
    return buffer.getvalue()
