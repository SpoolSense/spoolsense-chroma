"""Read slicer plate assignments without loading mesh geometry."""

import io
import zlib
from collections import defaultdict
from dataclasses import dataclass
from zipfile import BadZipFile, ZipFile

from lxml import etree as ET

from .reader import MAX_UPLOAD, MIB, C, P, _InputError, _model, _Package, _part_path

PARTS = "Metadata/model_settings.config"


def _value(element, key, default=None):
    node = element.find(f"metadata[@key='{key}']")
    return node.get("value", default) if node is not None else default


def _plates(package):
    if PARTS not in package.names:
        return []
    return package.xml(PARTS, 4 * MIB).findall("plate")


def plate_options(data):
    if len(data) > MAX_UPLOAD or data.count(b"PK\x01\x02") > 4096:
        raise _InputError("3MF upload exceeds the package limits")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            plates = _plates(_Package(archive))
            return [
                {
                    "id": index,
                    "name": _value(plate, "plater_name", "")[:256] or f"Plate {index}",
                    "objects": len(plate.findall("model_instance")),
                }
                for index, plate in enumerate(plates, 1)
            ]
    except (BadZipFile, ET.XMLSyntaxError, KeyError, zlib.error, EOFError) as exc:
        raise _InputError("Invalid 3MF plate metadata") from exc


@dataclass
class PlateSelection:
    indices: set[int]
    object_ids: set[str]
    metadata: ET._Element


def select_plate(package, root, plate_id):
    """Match a plate's assignments to build items in source order."""
    plates = _plates(package)
    if not 1 <= plate_id <= len(plates):
        raise _InputError("Choose an available plate from this model")
    plate = plates[plate_id - 1]
    requested = set()
    try:
        for item in plate.findall("model_instance"):
            key = (_value(item, "object_id"), int(_value(item, "instance_id")))
            if key[0] is None or key[1] < 0 or key in requested:
                raise ValueError
            requested.add(key)
    except (TypeError, ValueError) as exc:
        raise _InputError("Invalid plate instance assignment") from exc
    counts = defaultdict(int)
    indices, found = set(), set()
    for index, item in enumerate(root.iterfind(C + "build/" + C + "item")):
        ident = item.get("objectid")
        key = (ident, counts[ident])
        counts[ident] += 1
        if key in requested:
            indices.add(index)
            found.add(key)
    if found != requested or not indices:
        raise _InputError("The selected plate is empty or references missing instances")
    return PlateSelection(indices, {ident for ident, _ in requested}, plate)


def _object_ref(element, path):
    reference = element.get(P + "path")
    return (
        _part_path(reference, path) if reference is not None else path,
        element.get("objectid"),
    )


def plate_resources(package, root_model, root_path, selection):
    """Collect the resources reachable from the chosen build items in each model part."""
    models = {root_path: root_model.objects}
    objects = defaultdict(set)
    pending = [
        _object_ref(item, root_path)
        for index, item in enumerate(root_model.root.iterfind(C + "build/" + C + "item"))
        if index in selection.indices
    ]
    while pending:
        path, ident = pending.pop()
        if ident in objects[path]:
            continue
        if path not in models:
            models[path] = _model(package, path, set()).objects
        obj = models[path].get(ident)
        if obj is None:
            raise _InputError("Plate references an unknown object")
        objects[path].add(ident)
        pending.extend(
            _object_ref(ref, path)
            for ref in obj.iterfind(C + "components/" + C + "component")
        )
    return objects
