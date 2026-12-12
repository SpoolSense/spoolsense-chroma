"""Numbered upright test tiles carrying selected recipes without re-solving."""

import io
import json
import math
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .reader import CORE, MODEL_REL, RELATIONSHIPS
from .writer import (
    BAMBU_MAX_MIXED_FILAMENTS,
    ORCA_MAX_FILAMENT_SLOTS,
    _recipe_key,
    convert_3mf,
)

MAX_SWATCHES = 36
FACES = (
    (0, 2, 1),
    (0, 3, 2),
    (4, 5, 6),
    (4, 6, 7),
    (0, 1, 5),
    (0, 5, 4),
    (1, 2, 6),
    (1, 6, 5),
    (2, 3, 7),
    (2, 7, 6),
    (3, 0, 4),
    (3, 4, 7),
)
SEGMENTS = {
    "a": (0.6, 3.6, 1.8, 0.6),
    "g": (0.6, 1.8, 1.8, 0.6),
    "d": (0.6, 0, 1.8, 0.6),
    "f": (0, 2.4, 0.6, 1.2),
    "b": (2.4, 2.4, 0.6, 1.2),
    "e": (0, 0.6, 0.6, 1.2),
    "c": (2.4, 0.6, 0.6, 1.2),
}
DIGITS = (
    "abcdef",
    "bc",
    "abged",
    "abgcd",
    "fgbc",
    "afgcd",
    "afgecd",
    "abc",
    "abcdefg",
    "abfgcd",
)


def swatch_3mf(
    targets: list[str],
    *,
    title: str = "Chroma recipe test tiles",
    names: list[str] | None = None,
    columns: int = 6,
    shared_base: bool = False,
) -> bytes:
    """Create 1–36 numbered tiles, each with a 6 mm upright tower.

    Separate tiles use their target color for the base and raised number.
    The shared-base layout uses white for the plate and black for the numbers;
    those colors must already be present among the targets.
    """
    if not 1 <= len(targets) <= MAX_SWATCHES or len(set(targets)) != len(targets):
        raise ValueError("Choose between 1 and 36 distinct target colors")
    if names is not None and len(names) != len(targets):
        raise ValueError("Supply one name per target")
    if columns < 1:
        raise ValueError("Supply at least one column")
    if shared_base and not {"#FFFFFF", "#000000"}.issubset(targets):
        raise ValueError("A shared base requires white and black targets")
    model = ET.Element("model", {"xmlns": CORE, "unit": "millimeter"})
    ET.SubElement(model, "metadata", name="Title").text = title
    resources = ET.SubElement(model, "resources")
    colors = ET.SubElement(resources, "basematerials", id="1")
    for i, color in enumerate(targets):
        name = f"{i + 1:02d} {names[i]}" if names is not None else f"Tile {i + 1}"
        ET.SubElement(colors, "base", name=name, displaycolor=color + "FF")
    columns = min(columns, len(targets))
    parts = []
    labels = []
    for i in range(len(targets)):
        row, col = divmod(i, columns)
        x, y = col * (20 if shared_base else 14), row * 20
        if shared_base:
            boxes = [(x + 6, y + 10, 1.2, 8, 8, 6)]
        else:
            boxes = [(x, y, 0, 12, 18, 1.2), (x + 2, y + 8, 1.2, 8, 8, 6)]
        digits = str(i + 1)
        cell_width = 20 if shared_base else 12
        start = x + (cell_width - (len(digits) * 3.6 - 0.6)) / 2
        for place, digit in enumerate(digits):
            for segment in DIGITS[int(digit)]:
                dx, dy, width, depth = SEGMENTS[segment]
                number_boxes = labels if shared_base else boxes
                number_boxes.append(
                    (start + place * 3.6 + dx, y + 3 + dy, 1.2, width, depth, 0.6)
                    if shared_base
                    else (
                        start + place * 3.6 + dx,
                        y + 1.5 + dy,
                        1.2,
                        width,
                        depth,
                        0.6,
                    )
                )
        name = f"{i + 1:02d} {names[i]}" if names is not None else f"Tile {i + 1:02d}"
        parts.append((name, i, boxes))
    if shared_base:
        rows = math.ceil(len(targets) / columns)
        parts.extend(
            [
                (
                    "Shared base",
                    targets.index("#FFFFFF"),
                    [(0, 0, 0, columns * 20, rows * 20, 1.2)],
                ),
                ("Numbers", targets.index("#000000"), labels),
            ]
        )
    for i, (name, color_index, boxes) in enumerate(parts):
        obj = ET.SubElement(
            resources,
            "object",
            id=str(i + 2),
            type="model",
            name=name,
            pid="1",
            pindex=str(color_index),
        )
        mesh = ET.SubElement(obj, "mesh")
        vertices = ET.SubElement(mesh, "vertices")
        triangles = ET.SubElement(mesh, "triangles")
        for box_index, (bx, by, bz, w, d, h) in enumerate(boxes):
            for vx, vy, vz in (
                (bx, by, bz),
                (bx + w, by, bz),
                (bx + w, by + d, bz),
                (bx, by + d, bz),
                (bx, by, bz + h),
                (bx + w, by, bz + h),
                (bx + w, by + d, bz + h),
                (bx, by + d, bz + h),
            ):
                ET.SubElement(
                    vertices, "vertex", x=f"{vx:.4f}", y=f"{vy:.4f}", z=f"{vz:.4f}"
                )
            for face in FACES:
                ET.SubElement(
                    triangles,
                    "triangle",
                    **{
                        f"v{j + 1}": str(box_index * 8 + vertex)
                        for j, vertex in enumerate(face)
                    },
                )
    assembly_id = str(len(parts) + 2)
    assembly = ET.SubElement(
        resources,
        "object",
        id=assembly_id,
        type="model",
        name=title,
    )
    components = ET.SubElement(assembly, "components")
    for i in range(len(parts)):
        ET.SubElement(components, "component", objectid=str(i + 2))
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
            ("3D/3dmodel.model", model),
            ("_rels/.rels", rels),
            ("[Content_Types].xml", types),
        ]:
            archive.writestr(
                ZipInfo(path),
                ET.tostring(root, encoding="utf-8", xml_declaration=True),
                compress_type=ZIP_DEFLATED,
            )
    return buffer.getvalue()


def _sample_plates(recipes: list[dict], max_mixes: int) -> list[slice]:
    plates = []
    start = 0
    mixes = set()
    for index, recipe in enumerate(recipes):
        indices = recipe["indices"]
        mix = _recipe_key(indices, recipe["ratios"]) if len(indices) > 1 else None
        if index - start == MAX_SWATCHES or (
            mix is not None and mix not in mixes and len(mixes) == max_mixes
        ):
            plates.append(slice(start, index))
            start = index
            mixes.clear()
        if mix is not None:
            mixes.add(mix)
    plates.append(slice(start, len(recipes)))
    return plates


def color_sample_download(
    filaments: list[dict], recipes: list[dict], targets: list[str], *,
    target: str, warnings: list[str], mix_model: str,
    prediction: dict | None = None, calibration: dict | None = None,
    print_context: dict | None = None, response_profile: dict | None = None,
) -> tuple[bytes, str]:
    """Download one sample plate directly, or a ZIP of numbered sample plates."""
    if not 1 <= len(targets) <= 256 or len(recipes) != len(targets):
        raise ValueError("Supply one recipe for each of 1 to 256 target colors")
    max_mixes = (
        ORCA_MAX_FILAMENT_SLOTS - len(filaments) if target == "orca" else BAMBU_MAX_MIXED_FILAMENTS
    )
    plates = _sample_plates(recipes, max_mixes)
    if len(plates) == 1:
        data = convert_3mf(
            swatch_3mf(targets), filaments, recipes, targets, target=target,
            prediction=prediction, mix_model=mix_model,
            response_profile=response_profile, print_context=print_context,
        )
        filename = f"chroma-color-sample-{targets[0][1:]}.3mf" if len(targets) == 1 else "chroma-color-samples.3mf"
        return data, filename
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", (
            "Chroma color samples\n\n"
            "Open each plate's 3MF directly in the selected slicer. Recipes are already assigned.\n"
            "Review filament mapping, print settings and placement before printing.\n"
            "Each plate has its own numbered color key. Compare vertical faces, then\n"
            "adjust recipes in Chroma and download new samples before printing the model.\n"
        ))
        for number, plate_range in enumerate(plates, start=1):
            batch = swatch_bundle(
                filaments, recipes[plate_range], targets[plate_range],
                target=target, warnings=warnings, mix_model=mix_model, prediction=prediction,
                calibration=calibration, print_context=print_context, response_profile=response_profile,
            )
            with ZipFile(io.BytesIO(batch)) as plate:
                for name in plate.namelist():
                    archive.writestr(f"plate-{number:02d}/{name}", plate.read(name))
    return output.getvalue(), "chroma-color-samples.zip"


def swatch_bundle(
    filaments: list[dict],
    recipes: list[dict],
    targets: list[str],
    *,
    target: str,
    warnings: list[str],
    mix_model: str,
    prediction: dict | None = None,
    calibration: dict | None = None,
    print_context: dict | None = None,
    response_profile: dict | None = None,
) -> bytes:
    """Return an exported slicer project and numbered text/JSON recipe keys."""
    if calibration is not None:
        warnings = [*warnings, (
            "The declared calibration context does not configure the exported printer, "
            "nozzle or process. Match those settings in the slicer before relying on "
            "measured predictions; Bambu exports start with P3C/0.4 mm/0.20 mm presets."
        )]
    source = swatch_3mf(targets)
    converted = convert_3mf(
        source, filaments, recipes, targets, target=target, prediction=prediction,
        mix_model=mix_model, response_profile=response_profile, print_context=print_context,
    )
    columns = min(6, len(targets))
    rows = math.ceil(len(targets) / columns)
    key = {
        "slicer": target,
        "mix_model": mix_model,
        "prediction": prediction,
        "filaments": [{"slot": i + 1, **f} for i, f in enumerate(filaments)],
        "tiles": [
            {
                "number": i + 1,
                "target_hex": color,
                "physical_slots": [index + 1 for index in recipe["indices"]],
                **{k: v for k, v in recipe.items() if k != "indices"},
            }
            for i, (color, recipe) in enumerate(zip(targets, recipes, strict=True))
        ],
        "warnings": warnings,
    }
    if calibration is not None:
        key.update(calibration=calibration, print_context=print_context)
    if response_profile is not None:
        key.update(response_profile=response_profile, print_context=print_context)
    lines = [
        "Chroma recipe test tiles",
        "",
        (
            f"{len(targets)} tiles, {columns} columns x {rows} rows; maximum footprint "
            f"{columns * 14 - 2} x {rows * 20 - 2} mm."
        ),
        "Each tile has a 1.2 mm base and an 8 x 8 x 6 mm upright tower (7.2 mm total).",
        "Numbers are raised in the same recipe as their tile; inspect in angled light.",
        "Numbering runs left to right, front (low Y) row first.",
        "",
        "Open chroma-test-swatches-ss_chroma.3mf directly in the chosen slicer.",
        "Recipes are already assigned. Do not convert this file again in Chroma.",
        "For Orca, apply the published color settings using your own printer profile.",
        "Confirm physical slot order, placement and purge requirements before printing.",
        "Use the actual nozzle and a supported fixed layer height. Keep towers upright.",
        "Judge the vertical faces, not just the top surface. Record filament brand/batch,",
        "nozzle, layer height and lighting with results. Printed accuracy is unverified.",
        "",
        "Physical slots:",
        *[f"{i + 1}: {f['name']} ({f['hex']})" for i, f in enumerate(filaments)],
        "",
        "Tile | Target | Prediction | Estimated delta E 2000 | Recipe | Prediction source",
    ]
    for tile in key["tiles"]:
        mix = " + ".join(
            f"slot {slot} {ratio:.0%}"
            for slot, ratio in zip(tile["physical_slots"], tile["ratios"], strict=True)
        )
        lines.append(
            f"{tile['number']:02d} | {tile['target_hex']} | {tile['predicted_hex']} | "
            f"{tile['delta_e']:.2f} | {mix} | {tile.get('prediction_source', mix_model)}"
        )
    lines.extend(["", *warnings, ""])
    if prediction is not None:
        lines.extend(["Prediction settings: " + json.dumps(prediction),
                      "These settings do not configure slicer geometry.", ""])
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in [
            ("chroma-test-swatches-ss_chroma.3mf", converted),
            ("color-key.json", json.dumps(key, indent=2).encode()),
            ("color-key.txt", "\n".join(lines).encode()),
        ]:
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
