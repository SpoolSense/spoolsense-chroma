"""Build an unsliced Bambu Studio or OrcaSlicer project from resolved color recipes."""

import io
import json
import math
import os
import sys
from array import array
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from xml.parsers import expat
from xml.sax.saxutils import XMLGenerator
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET

from .colors import hex_to_srgb, srgb_to_hex
from .limits import MAX_FILAMENTS
from .reader import (
    CORE,
    MAX_MODEL_XML_BYTES,
    MIB,
    MODEL_REL,
    NEGATIVE_WARNING,
    PRODUCTION,
    RELATIONSHIPS,
    SEGMENTATION,
    _check_source_palette_size,
    _hex,
    _model,
    _Package,
    _part_path,
    _published_colors,
    read_3mf,
)

MACHINE = "Bambu Lab P3C 0.4 nozzle"
PROCESS = "0.20mm Standard @BBL P3C"
FILAMENT = "Generic PLA @BBL P3C"
VERSION = "02.09.02.62"
# Bambu Studio 2.9.2.62 permits 64 mixes in addition to 32 physical slots.
BAMBU_MAX_MIXED_FILAMENTS = 64
# OrcaSlicer 2.5.3 shares its 32 paint states between physical slots and mixes.
ORCA_MAX_FILAMENT_SLOTS = 32
MODEL = "3D/3dmodel.model"
SETTINGS = "Metadata/project_settings.config"
PARTS = "Metadata/model_settings.config"
PROFILE_METADATA = {
    "type",
    "name",
    "setting_id",
    "include",
    "inherits",
    "from",
    "instantiation",
    "compatible_printers",
    "description",
    "filament_id",
}


def _profile_candidates():
    if sys.platform == "win32":
        return [
            Path(folder) / "Bambu Studio" / "resources" / "profiles" / "BBL"
            for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")
            if (folder := os.environ.get(key))
        ]
    return [Path("/Applications/BambuStudio.app/Contents/Resources/profiles/BBL")]


def _profile_root():
    override = os.environ.get("CHROMA_BAMBU_PROFILES")
    if override is not None:
        return Path(override)
    candidates = _profile_candidates()
    for candidate in candidates:
        try:
            _profiles(candidate)
        except ValueError:
            continue
        return candidate
    # Preserve the normal profile-loading error when no installation is usable.
    return candidates[0] if candidates else Path("/Applications/BambuStudio.app/Contents/Resources/profiles/BBL")


def conversion_profile_available(target="bambu") -> bool:
    if target != "bambu":
        return target == "orca"
    try:
        _profiles(_profile_root())
    except ValueError:
        return False
    return True


@lru_cache(maxsize=4)
def _profiles(root):
    def load(kind, name):
        preset = json.loads(
            (root / kind / (name + ".json")).read_text(encoding="utf-8")
        )
        settings = load(kind, preset["inherits"]) if "inherits" in preset else {}
        for included in preset.get("include", []):
            settings.update(load(kind, included))
        settings.update(preset)
        return settings

    try:
        return (
            load("machine", MACHINE),
            load("process", PROCESS),
            load("filament", FILAMENT),
        )
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(
            "P3C export requires Bambu Studio 2.9.2.62 stock profiles. "
            "Set CHROMA_BAMBU_PROFILES to the resources/profiles/BBL folder."
        ) from exc


def _rgb(value):
    return srgb_to_hex(hex_to_srgb(value))


def _recipe_key(indices, ratios):
    return tuple(sorted(zip(indices, ratios, strict=True)))


def _slots(filaments, recipes, targets):
    count = len(filaments)
    if not 1 <= count <= MAX_FILAMENTS:
        raise ValueError(f"Supply between 1 and {MAX_FILAMENTS} physical filaments")
    if len(targets) != len(recipes) or not targets:
        raise ValueError("Supply one recipe per target")
    if any(
        f.get("material", "PLA").strip().upper() not in {"PLA", "PLA+", "PLA PLUS"}
        for f in filaments
    ):
        raise ValueError(
            "Export uses Generic PLA profiles and supports PLA and PLA+ only"
        )
    colors = [_rgb(f["hex"]) for f in filaments]
    components, fractions = [""] * count, [""] * count
    target_slots, virtual = {}, {}
    for target, recipe in zip(targets, recipes, strict=True):
        indices = recipe["indices"]
        ratios = recipe["ratios"]
        if (
            not 1 <= len(indices) <= 3
            or len(indices) != len(ratios)
            or any(type(i) is not int or not 0 <= i < count for i in indices)
            or len(set(indices)) != len(indices)
            or not all(math.isfinite(r) and 0 < r <= 1 for r in ratios)
            or not math.isclose(sum(ratios), 1, rel_tol=0, abs_tol=1e-8)
        ):
            raise ValueError("Invalid physical slot indices or recipe ratios")
        if len(indices) > 1 and any(ratio < 0.1 for ratio in ratios):
            raise ValueError("Each mixed component must have at least 10 percent")
        key = _recipe_key(indices, ratios)
        if len(key) == 1:
            slot = key[0][0] + 1
        else:
            if key not in virtual:
                colors.append(_rgb(recipe["predicted_hex"]))
                components.append(",".join(str(i + 1) for i, _ in key))
                fractions.append(",".join(format(r, ".10g") for _, r in key))
                virtual[key] = len(colors)
            slot = virtual[key]
        target_slots[_rgb(target)] = slot
    return target_slots, colors, components, fractions


def _project_settings(colors, components, fractions):
    machine, process, filament = _profiles(_profile_root())
    size = len(colors)
    result = {
        k: v
        for preset in (machine, process)
        for k, v in preset.items()
        if k not in PROFILE_METADATA
    }
    # Studio flattens per-filament variant arrays in slot-major order.
    result.update(
        {
            k: v * size if isinstance(v, list) else v
            for k, v in filament.items()
            if k not in PROFILE_METADATA
        }
    )
    variants = len(filament["filament_extruder_variant"])
    result.update(
        version=VERSION,
        name="project_settings",
        **{"from": "project"},
        printer_settings_id=MACHINE,
        print_settings_id=PROCESS,
        filament_settings_id=[FILAMENT] * size,
        filament_ids=[filament["filament_id"]] * size,
        filament_self_index=[
            str(i) for i in range(1, size + 1) for _ in range(variants)
        ],
        filament_colour=colors,
        filament_is_mixed=["1" if c else "0" for c in components],
        filament_colour_type=["1" if c else "2" for c in components],
        filament_mixed_components=components,
        filament_mixed_sublayer_ratios=fractions,
        filament_mixed_gradient=["0"] * size,
        filament_mixed_gradient_per_part=["0"] * size,
        filament_mixed_gradient_range=[""] * size,
        filament_mixed_gradient_curve=[""] * size,
        enable_mixed_color_sublayer="1",
        wipe_tower_x=["18"],
        wipe_tower_y=["18"],
        inherits_group=[""] * (size + 2),
        different_settings_to_system=[
            "enable_mixed_color_sublayer",
            *([""] * (size + 1)),
        ],
    )
    return result


def _leaf(slot):
    if slot < 3:
        return str(slot * 4)
    extra, last = divmod(slot - 3, 15)
    return f"{last:X}" + "F" * extra + "C"


def _remap_paint(code, slots):
    """Keep the split topology and traversal order while replacing leaf states."""
    if len(code) > 8192:
        raise ValueError("Paint tree exceeds the supported size")
    stream = iter(reversed(code))
    output = []

    def visit(depth):
        if depth > 32:
            raise ValueError("Paint tree exceeds the supported depth")
        digit = next(stream)
        node = int(digit, 16)
        splits, state = node & 3, node >> 2
        if splits:
            if state >= 3 or (splits == 3 and state):
                raise ValueError("Invalid subdivision")
            output.append(digit)
            for _ in range(splits + 1):
                visit(depth + 1)
        else:
            if state == 3:
                extension = int(next(stream), 16)
                while extension == 15:
                    state += 15
                    extension = int(next(stream), 16)
                state += extension
            output.extend(reversed(_leaf(slots[state] if state else 0)))

    try:
        visit(0)
        if next(stream, None) is not None:
            raise ValueError("Trailing paint data")
    except (KeyError, StopIteration, ValueError) as exc:
        raise ValueError("Unsupported or unmapped Bambu filament paint") from exc
    return "".join(reversed(output))


def _metadata(parent, key, value):
    return ET.SubElement(parent, "metadata", key=key, value=str(value))


def _native_parts(package, slots, selection=None, unused_slots=frozenset()):
    source = selection.metadata.getparent() if selection else package.xml(PARTS, 4 * MIB)
    if selection is None and len(source.findall("plate")) != 1:
        raise ValueError("Conversion currently supports one source plate")
    chosen = selection.metadata if selection else source.find("plate")
    result = ET.Element("config")
    for old in source.findall("object"):
        if selection and old.get("id") not in selection.object_ids:
            continue
        obj = ET.SubElement(result, "object", id=old.attrib["id"])
        for original, item in [
            (old, obj),
            *[
                (
                    part,
                    ET.SubElement(
                        obj,
                        "part",
                        id=part.attrib["id"],
                        subtype=part.get("subtype", "normal_part"),
                    ),
                )
                for part in old.findall("part")
            ],
        ]:
            if item.get("subtype", "normal_part") not in {"normal_part", "negative_part"}:
                raise ValueError("Conversion requires printable model parts")
            for meta in original.findall("metadata"):
                key, value = meta.get("key"), meta.get("value")
                if key in {"name", "matrix"} and value is not None:
                    _metadata(item, key, value)
                elif key == "extruder" and item.get("subtype") != "negative_part":
                    index = int(value)
                    if index:
                        if index not in slots and index not in unused_slots:
                            raise ValueError(
                                "An object or part uses an unmapped filament"
                            )
                        _metadata(item, "extruder", slots.get(index, 1))
            if item is obj and obj.find("metadata[@key='extruder']") is None:
                _metadata(obj, "extruder", slots.get(1, 1))
    plate = ET.SubElement(result, "plate")
    _metadata(plate, "plater_id", 1)
    instance_order = {}
    if selection:
        for original in chosen.findall("model_instance"):
            ident = int(original.find("metadata[@key='object_id']").get("value"))
            number = int(original.find("metadata[@key='instance_id']").get("value"))
            instance_order.setdefault(ident, []).append(number)
        instance_order = {ident: sorted(numbers) for ident, numbers in instance_order.items()}
    for original in chosen.findall("model_instance"):
        instance = ET.SubElement(plate, "model_instance")
        for key in ("object_id", "instance_id", "identify_id"):
            value = original.find(f"metadata[@key='{key}']")
            if value is not None:
                number = int(value.attrib["value"])
                if key == "object_id":
                    object_id = number
                elif key == "instance_id" and selection:
                    number = instance_order[object_id].index(number)
                _metadata(instance, key, number)
    if not selection and source.find("assemble") is not None:
        result.append(deepcopy(source.find("assemble")))
    return result


def _published_metadata(colors, components, fractions):
    # Orca 2.5.3 uses INI in the root model metadata. ConfigOptionStrings joins
    # slot cells with semicolons, while ConfigOptionBools uses commas.
    count = len(colors)
    flags = ["1" if c else "0" for c in components]
    off = ",".join(["0"] * count)
    empty = ";".join([""] * count) if count > 1 else '""'
    mixed = {
        "filament_is_mixed": ",".join(flags),
        "filament_mixed_components": ";".join(components) or empty,
        "filament_mixed_sublayer_ratios": ";".join(fractions) or empty,
        "filament_mixed_gradient": off,
        "filament_mixed_gradient_per_part": off,
        "filament_mixed_gradient_range": empty,
        "filament_mixed_gradient_curve": empty,
    }
    process = "enable_mixed_color_sublayer"
    payload = {process: "1", "filament_colour": ";".join(colors), **mixed}
    materials = [
        {
            "slot": slot,
            "keys": list(mixed) if components[slot] else [],
            "publish_type": not components[slot],
            "type": "PLA" if not components[slot] else "",
            "publish_color": True,
            "color": color,
        }
        for slot, color in enumerate(colors)
    ]
    return [
        ("orca_published", "1"),
        ("orca_published_keys", json.dumps([process])),
        ("orca_published_material_keys", json.dumps(materials)),
        ("orca_published_config", "".join(f"{k} = {v}\n" for k, v in payload.items())),
    ]


def _write_model_metadata(xml, fields):
    for name, value in fields:
        xml.startElement("metadata", {"name": name})
        xml.characters(value)
        xml.endElement("metadata")


def _native_model(
    raw, path, root, remap, metadata, selection=None, resources=None, offset=(0, 0)
):
    # A SAX pass avoids retaining hundreds of thousands of XML triangle elements.
    # Only geometry, placement and filament paint are carried into the new project.
    output = io.BytesIO()
    xml = XMLGenerator(output, encoding="utf-8", short_empty_elements=True)
    refs = set()
    elements = {
        "model",
        "resources",
        "object",
        "mesh",
        "vertices",
        "vertex",
        "triangles",
        "triangle",
        "components",
        "component",
        "build",
        "item",
    }
    retained = {
        "id",
        "name",
        "type",
        "unit",
        "objectid",
        "transform",
        "printable",
        "x",
        "y",
        "z",
        "v1",
        "v2",
        "v3",
        "paint_color",
    }

    skipped = 0
    build_index = -1
    selected_objects = resources.get(path, ()) if resources is not None else ()

    def start(qname, attrs):
        nonlocal skipped, build_index
        if skipped:
            skipped += 1
            return
        if not qname.startswith(CORE + "}"):
            raise ValueError("Unsupported native 3MF model extension")
        tag = qname.split("}", 1)[1]
        if selection is not None:
            if tag == "item":
                if path == root:
                    build_index += 1
                if path != root or build_index not in selection.indices:
                    skipped = 1
                    return
            if tag == "object" and attrs.get("id") not in selected_objects:
                skipped = 1
                return
        if tag == "metadata":
            return
        if tag not in elements or "pid" in attrs:
            raise ValueError("Unsupported native 3MF model resource")
        selected = {k: v for k, v in attrs.items() if k in retained}
        if PRODUCTION + "}path" in attrs:
            referenced = _part_path(attrs[PRODUCTION + "}path"], path)
            if not referenced.endswith(".model"):
                raise ValueError("Unsupported component reference")
            refs.add(referenced)
            selected["p:path"] = "/" + referenced
        if PRODUCTION + "}UUID" in attrs:
            selected["p:UUID"] = attrs[PRODUCTION + "}UUID"]
        if "paint_color" not in selected and SEGMENTATION[1:] in attrs:
            selected["paint_color"] = attrs[SEGMENTATION[1:]]
        if "paint_color" in selected:
            selected["paint_color"] = remap(selected["paint_color"])
        if tag == "model":
            selected.update(
                xmlns=CORE,
                **{
                    "xml:lang": "en-US",
                    "xmlns:p": PRODUCTION,
                    "xmlns:BambuStudio": "http://schemas.bambulab.com/package/2021",
                },
            )
        if tag == "item" and path == root and selection:
            fields = selected.get(
                "transform", "1 0 0 0 1 0 0 0 1 0 0 0"
            ).split(maxsplit=12)
            matrix = [float(v) for v in fields]
            if len(matrix) != 12:
                raise ValueError("Invalid build transform")
            matrix[9] += offset[0]
            matrix[10] += offset[1]
            selected["transform"] = " ".join(map(str, matrix))
        xml.startElement(tag, selected)
        if tag == "model" and path == root:
            _write_model_metadata(xml, metadata)

    def end(qname):
        nonlocal skipped
        if skipped:
            skipped -= 1
            return
        tag = qname.split("}")[-1]
        if tag != "metadata":
            xml.endElement(tag)

    def reject_doctype(*args):
        raise ValueError("DOCTYPE declarations are unsupported in 3MF packages")

    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.StartDoctypeDeclHandler = reject_doctype
    xml.startDocument()
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("Invalid native 3MF model XML") from exc
    return output.getvalue(), sorted(refs)


def _relations(paths):
    root = ET.Element("Relationships", xmlns=RELATIONSHIPS)
    for i, path in enumerate(paths, 1):
        ET.SubElement(
            root, "Relationship", Target="/" + path, Id=f"rel-{i}", Type=MODEL_REL
        )
    return ET.tostring(root, encoding="utf-8")


def _write_native(output, package, root, target_slots, metadata, plate=None, scene=None):
    has_project_settings = SETTINGS in package.names
    model = (
        _model(package, root, set())
        if plate is not None or not has_project_settings else None
    )
    if has_project_settings:
        colors = json.loads(package.read(SETTINGS, 4 * MIB)).get("filament_colour", [])
        _check_source_palette_size(len(colors))
    else:
        colors = _published_colors(model.root)
        if colors is None:
            return None
    valid_colors = {
        i: rgb for i, color in enumerate(colors, 1) if (rgb := _hex(color, set())) is not None
    }
    slots = {i: target_slots[rgb] for i, rgb in valid_colors.items() if rgb in target_slots}
    # The preview includes every resolved printable face in the targets. An
    # unused default can use a physical slot while paint retains strict mapping.
    unused_slots = valid_colors.keys() - slots.keys()
    remap = lru_cache(maxsize=32768)(lambda code: _remap_paint(code, slots))
    selection = None
    resources = None
    offset = (0, 0)
    if plate is not None:
        from .plates import plate_resources, select_plate

        selection = select_plate(package, model.root, plate)
        resources = plate_resources(package, model, root, selection)
        # Center the full-resolution geometry in XY without altering relative placements or Z.
        lower, upper = scene["plate_bounds"]
        offset = tuple(
            (128 - (low + high) / 2) / model.unit for low, high in zip(lower, upper)
        )
    parts = _native_parts(package, slots, selection, unused_slots)
    pending = [root]
    written = set()
    while pending:
        path = pending.pop()
        if path in written:
            continue
        written.add(path)
        model, refs = _native_model(
            package.read(path, MAX_MODEL_XML_BYTES), path, root, remap, metadata,
            selection, resources, offset,
        )
        output.writestr(path, model)
        if refs:
            directory, _, filename = path.rpartition("/")
            output.writestr(f"{directory}/_rels/{filename}.rels", _relations(refs))
            pending.extend(refs)
    return parts


def _write_portable(output, meshes, target_slots, metadata):
    assembly = str(len(meshes) + 1)
    parts = ET.Element("config")
    group = ET.SubElement(parts, "object", id=assembly)
    _metadata(group, "name", "Converted model")
    _metadata(group, "extruder", 1)
    # Portable models have no P3C bed origin. Translate the entire assembly
    # together to center it in XY and seat its lowest point at Z=0.
    lower = [math.inf] * 3
    upper = [-math.inf] * 3
    with output.open(MODEL, "w") as stream:
        xml = XMLGenerator(stream, encoding="utf-8", short_empty_elements=True)
        xml.startDocument()
        xml.startElement(
            "model",
            {
                "unit": "millimeter",
                "xml:lang": "en-US",
                "xmlns": CORE,
                "xmlns:BambuStudio": "http://schemas.bambulab.com/package/2021",
            },
        )
        _write_model_metadata(xml, metadata)
        xml.startElement("resources", {})
        for number, mesh in enumerate(meshes, 1):
            vertices = mesh["vertices"]
            triangles = mesh["triangles"]
            # Mark the referenced vertices, then assign their new indices as they are written.
            remap = array("i", [-1]) * len(vertices)
            for a, b, c in triangles:
                remap[a] = remap[b] = remap[c] = 0
            ident = str(number)
            part = ET.SubElement(group, "part", id=ident, subtype="normal_part")
            _metadata(part, "name", mesh["name"])
            _metadata(part, "extruder", target_slots[mesh["colors"][0]])
            xml.startElement("object", {"id": ident, "type": "model"})
            xml.startElement("mesh", {})
            xml.startElement("vertices", {})
            next_index = 0
            for index, vertex in enumerate(vertices):
                if remap[index] < 0:
                    continue
                remap[index] = next_index
                next_index += 1
                x, y, z = vertex
                xml.startElement("vertex", {"x": str(x), "y": str(y), "z": str(z)})
                xml.endElement("vertex")
                for axis, value in enumerate(vertex):
                    lower[axis] = min(lower[axis], value)
                    upper[axis] = max(upper[axis], value)
            xml.endElement("vertices")
            xml.startElement("triangles", {})
            for (a, b, c), color in zip(triangles, mesh["colors"], strict=True):
                xml.startElement(
                    "triangle",
                    {
                        "v1": str(remap[a]),
                        "v2": str(remap[b]),
                        "v3": str(remap[c]),
                        "paint_color": _leaf(target_slots[color]),
                    },
                )
                xml.endElement("triangle")
            xml.endElement("triangles")
            xml.endElement("mesh")
            xml.endElement("object")
        xml.startElement("object", {"id": assembly, "type": "model"})
        xml.startElement("components", {})
        for number in range(1, len(meshes) + 1):
            xml.startElement("component", {"objectid": str(number)})
            xml.endElement("component")
        xml.endElement("components")
        xml.endElement("object")
        xml.endElement("resources")
        offsets = []
        for axis, (low, high) in enumerate(zip(lower, upper, strict=True)):
            offsets.append(128 - (low + high) / 2 if axis < 2 else -low)
        xml.startElement("build", {})
        xml.startElement(
            "item",
            {
                "objectid": assembly,
                "transform": "1 0 0 0 1 0 0 0 1 " + " ".join(map(str, offsets)),
            },
        )
        xml.endElement("item")
        xml.endElement("build")
        xml.endElement("model")
        xml.endDocument()
    plate = ET.SubElement(parts, "plate")
    _metadata(plate, "plater_id", 1)
    instance = ET.SubElement(plate, "model_instance")
    _metadata(instance, "object_id", assembly)
    _metadata(instance, "instance_id", 0)
    return parts


def convert_3mf(
    data: bytes,
    filaments: list[dict],
    recipes: list[dict],
    targets: list[str],
    *,
    scene=None,
    plate: int | None = None,
    target="bambu",
    prediction: dict | None = None,
    mix_model: str | None = None,
    response_profile: dict | None = None,
    print_context: dict | None = None,
) -> bytes:
    """Convert supported single-plate Bambu projects and colored core 3MF assemblies.

    An optional scene must be the preview of the same archive. All geometry is
    read from the original file whenever preview simplification was active.
    """
    target_slots, colors, components, fractions = _slots(filaments, recipes, targets)
    if target == "bambu":
        mixes = len(colors) - len(filaments)
        if mixes > BAMBU_MAX_MIXED_FILAMENTS:
            raise ValueError(
                f"Bambu Studio supports up to {BAMBU_MAX_MIXED_FILAMENTS} mixed "
                f"filament slots. This project needs {mixes}. Reduce the number "
                "of distinct mixes."
            )
        settings = _project_settings(colors, components, fractions)
        metadata = [
            ("Application", "BambuStudio-" + VERSION),
            ("BambuStudio:3mfVersion", "1"),
        ]
    elif target == "orca":
        if len(colors) > ORCA_MAX_FILAMENT_SLOTS:
            raise ValueError(
                f"OrcaSlicer supports up to {ORCA_MAX_FILAMENT_SLOTS} total "
                f"filament slots. This project needs {len(colors)}. Reduce the "
                "physical palette or the number of distinct mixes."
            )
        settings = None
        metadata = _published_metadata(colors, components, fractions)
    else:
        raise ValueError("Unknown export target. Choose bambu or orca.")
    if scene is None or plate is not None and (
        scene.get("selected_plate") != plate or "plate_bounds" not in scene
    ):
        scene = read_3mf(data, plate=plate)
    if {t["hex"] for t in scene["targets"]} != set(target_slots):
        raise ValueError("Recipe targets differ from the colors in this 3MF")
    for warning in scene["warnings"]:
        if warning != NEGATIVE_WARNING and not warning.startswith("Preview geometry was simplified."):
            raise ValueError("Cannot convert this model. " + warning)
    buffer = io.BytesIO()
    with (
        ZipFile(io.BytesIO(data)) as source,
        ZipFile(buffer, "w", ZIP_DEFLATED, compresslevel=3) as output,
    ):
        package = _Package(source)
        parts = None
        if PARTS in package.names:
            root = package.root_model()
            parts = _write_native(output, package, root, target_slots, metadata, plate, scene)
        if parts is None:
            if NEGATIVE_WARNING in scene["warnings"]:
                raise ValueError("Cannot preserve negative volumes in this model format")
            root = MODEL
            scene = read_3mf(data, simplify=False, plate=plate)
            parts = _write_portable(output, scene["meshes"], target_slots, metadata)
        output.writestr("_rels/.rels", _relations([root]))
        types = ET.Element(
            "Types",
            xmlns="http://schemas.openxmlformats.org/package/2006/content-types",
        )
        for ext, content_type in (
            ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
            ("model", "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"),
            ("config", "application/octet-stream"),
        ):
            ET.SubElement(types, "Default", Extension=ext, ContentType=content_type)
        if prediction is not None:
            ET.SubElement(types, "Default", Extension="json", ContentType="application/json")
            audit = {
                "schema_version": 1, "prediction": prediction, "mix_model": mix_model,
                "filaments": filaments, "targets": targets, "recipes": recipes,
            }
            if response_profile is not None:
                audit.update(response_profile=response_profile, print_context=print_context)
            output.writestr("Metadata/chroma_prediction.json", json.dumps(audit, allow_nan=False))
        output.writestr("[Content_Types].xml", ET.tostring(types))
        output.writestr(PARTS, ET.tostring(parts, encoding="utf-8"))
        if settings is not None:
            output.writestr(SETTINGS, json.dumps(settings).encode())
    return buffer.getvalue()
