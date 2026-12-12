"""Read slicer plate assignments without loading mesh geometry."""

import io
import zlib
from collections import defaultdict
from zipfile import BadZipFile, ZipFile

from lxml import etree as ET

from .reader import MAX_UPLOAD, MIB, C, P, _InputError, _Package, _part_path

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


def select_plate(package, root, path, plate_id):
    """Return build indices and root resources reachable from a chosen plate."""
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
    indices, objects, found = set(), set(), set()
    for index, item in enumerate(root.iterfind(C + "build/" + C + "item")):
        ident = item.get("objectid")
        key = (ident, counts[ident])
        counts[ident] += 1
        if key in requested:
            indices.add(index)
            found.add(key)
            item_path = (
                _part_path(item.get(P + "path"), path)
                if P + "path" in item.attrib
                else path
            )
            if item_path == path:
                objects.add(ident)
    if found != requested or not indices:
        raise _InputError("The selected plate is empty or references missing instances")
    resources = {
        obj.get("id"): obj for obj in root.iterfind(C + "resources/" + C + "object")
    }
    pending = list(objects)
    while pending:
        ident = pending.pop()
        obj = resources.get(ident)
        if obj is None:
            raise _InputError("Plate references an unknown object")
        for ref in obj.iterfind(C + "components/" + C + "component"):
            child_path = (
                _part_path(ref.get(P + "path"), path)
                if P + "path" in ref.attrib
                else path
            )
            child = ref.get("objectid")
            if child_path == path and child not in objects:
                objects.add(child)
                pending.append(child)
    return indices, objects, plate
