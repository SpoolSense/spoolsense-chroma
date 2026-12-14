"""Bounded, in-memory 3MF preview. All placement coordinates are in millimeters."""

import io
import json
import re
import zlib
from array import array
from dataclasses import dataclass, field
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import numpy as np
from lxml import etree as ET

from .limits import MAX_MODEL_BYTES

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MATERIAL = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
MODEL_REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
C = f"{{{CORE}}}"
M = f"{{{MATERIAL}}}"
P = f"{{{PRODUCTION}}}"
UNITS = {
    "micron": 0.001,
    "millimeter": 1,
    "centimeter": 10,
    "meter": 1000,
    "inch": 25.4,
    "foot": 304.8,
}
UNASSIGNED = "#A0A0A0"
MIB = 1024 * 1024
MAX_UPLOAD = MAX_MODEL_BYTES
MAX_EXPANDED_BYTES = 256 * MIB
MAX_MODEL_XML_BYTES = 128 * MIB
MAX_TRIANGLES = 5_000_000
MAX_VERTICES = 4_000_000
MAX_TARGETS = 256
MAX_SOURCE_PALETTE = 256
MAX_INSTANCES = 4096
MAX_ELEMENTS = 3_200_000
MAX_STRUCTURE = 30_000
MAX_PAINT_PATTERNS = 65_536
NEGATIVE_WARNING = "Negative volumes are omitted from the preview. Cutouts are retained in native exports."
PREVIEW_TRIANGLES = 28_000
SEGMENTATION = "{http://schemas.slic3r.org/3mf/2017/06}mmu_segmentation"


class _InputError(ValueError):
    """A bounded diagnostic that can be displayed to the uploader."""


def _part_path(path: str, parent: str = "") -> str:
    path = unquote(path)
    if any(ch in path for ch in ("\\", ":", "?", "#", "\x00")) or path.startswith("//"):
        raise _InputError("Invalid 3MF package path")
    if path.startswith("/"):
        path = path[1:]
    elif "/" in parent:
        path = parent.rsplit("/", 1)[0] + "/" + path
    if any(part in {"", ".", ".."} for part in path.split("/")):
        raise _InputError("Invalid 3MF package path")
    return path


class _Package:
    def __init__(self, archive):
        self.archive = archive
        self.names = {}
        self.elements = self.structure = 0
        entries = archive.infolist()
        if len(entries) > 4096:
            raise _InputError("3MF package has too many ZIP entries")
        if sum(e.file_size for e in entries) > MAX_EXPANDED_BYTES:
            raise _InputError(
                f"3MF expanded contents exceed the {MAX_EXPANDED_BYTES // MIB} MiB limit"
            )
        for entry in entries:
            name = entry.orig_filename
            if name.startswith("/") or "\x00" in name:
                raise _InputError("Invalid 3MF ZIP entry name")
            name = _part_path(name.rstrip("/"))
            if not entry.is_dir():
                if name in self.names:
                    raise _InputError("Duplicate 3MF ZIP entry")
                self.names[name] = entry

    def read(self, path, limit):
        entry = self.names.get(path)
        if entry is None:
            raise _InputError("A referenced 3MF package part is missing")
        if entry.file_size > limit:
            raise _InputError("3MF package part exceeds the preview size limit")
        if entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or entry.flag_bits & 1:
            raise _InputError("Unsupported 3MF ZIP compression or encryption")
        # Limit each inflate call even if a ZIP entry lies about its expanded size.
        with self.archive.open(entry) as stream:
            return b"".join(iter(lambda: stream.read(65536), b""))

    def xml(self, path, limit=MIB, meshes=None):
        raw = self.read(path, limit)
        parser = ET.XMLPullParser(
            events=("end",),
            resolve_entities=False,
            load_dtd=False,
            no_network=True,
            remove_comments=True,
            remove_pis=True,
            collect_ids=False,
        )
        for i in range(0, len(raw), 65536):
            parser.feed(raw[i : i + 65536])
            for _, item in parser.read_events():
                self.elements += 1
                if meshes is not None and item.tag in (C + "vertex", C + "triangle"):
                    parent = item.getparent()
                    mesh = parent.getparent() if parent is not None else None
                    if mesh is None or mesh.tag != C + "mesh":
                        raise _InputError("3MF geometry outside mesh")
                    if mesh not in meshes:
                        meshes[mesh] = _Geometry()
                    geometry = meshes[mesh]
                    if item.tag == C + "vertex":
                        if parent.tag != C + "vertices":
                            raise _InputError("Invalid 3MF vertex list")
                        geometry.points.extend(
                            float(item.attrib[k]) for k in ("x", "y", "z")
                        )
                    else:
                        if parent.tag != C + "triangles":
                            raise _InputError("Invalid 3MF triangle list")
                        geometry.faces.extend(
                            int(item.attrib[k]) for k in ("v1", "v2", "v3")
                        )
                        properties = tuple(
                            item.get(k) for k in ("pid", "p1", "p2", "p3")
                        )
                        paint = item.get("paint_color") or item.get(SEGMENTATION)
                        group = geometry.groups.setdefault(
                            (*properties, paint), len(geometry.groups)
                        )
                        if len(geometry.groups) > MAX_PAINT_PATTERNS:
                            raise _InputError(
                                "Too many distinct paint patterns in one mesh"
                            )
                        geometry.face_groups.append(group)
                    parent.remove(item)
                else:
                    self.structure += 1
                if self.elements > MAX_ELEMENTS or self.structure > MAX_STRUCTURE:
                    raise _InputError("3MF XML exceeds the preview element limit")
        root = parser.close()
        if root.getroottree().docinfo.doctype:
            raise _InputError("DOCTYPE declarations are unsupported in 3MF packages")
        return root

    def root_model(self):
        rels = self.xml("_rels/.rels", MIB)
        starts = [
            r
            for r in rels.iterfind(f"{{{RELATIONSHIPS}}}Relationship")
            if r.get("Type") == MODEL_REL
        ]
        if len(starts) != 1 or starts[0].get("TargetMode", "Internal") != "Internal":
            raise _InputError("Expected one internal 3MF start model relationship")
        return _part_path(starts[0].get("Target", ""))


def _hex(value, warnings):
    if not isinstance(value, str) or not re.fullmatch(
        r"#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?", value
    ):
        return None
    if len(value) == 9 and value[-2:].upper() != "FF":
        warnings.add("Transparent colors are shown as opaque RGB.")
    return value[:7].upper()


@dataclass
class _Geometry:
    points: array = field(default_factory=lambda: array("d"))
    faces: array = field(default_factory=lambda: array("i"))
    face_groups: array = field(default_factory=lambda: array("H"))
    groups: dict = field(default_factory=dict)


@dataclass
class _Model:
    root: ET._Element
    unit: float
    objects: dict
    palettes: dict
    meshes: dict


def _model(package, path, warnings):
    meshes = {}
    root = package.xml(path, MAX_MODEL_XML_BYTES, meshes)
    if root.tag != C + "model" or root.get("unit", "millimeter") not in UNITS:
        raise _InputError("Expected a core 3MF model with a supported length unit")
    if any(
        root.nsmap.get(prefix) not in {CORE, MATERIAL, PRODUCTION}
        for prefix in root.get("requiredextensions", "").split()
    ):
        warnings.add(
            "The model requires an unsupported extension. Its preview may be incomplete."
        )
    objects, palettes = {}, {}
    resources = root.find(C + "resources")
    if resources is None:
        raise _InputError("3MF model has no resources")
    seen = set()
    for item in resources:
        key = item.get("id")
        if key is not None:
            if key in seen:
                raise _InputError("Duplicate resource ID in a 3MF model")
            seen.add(key)
        if item.tag == C + "object":
            objects[key] = item
        elif item.tag == C + "basematerials":
            palettes[key] = [
                _hex(e.get("displaycolor"), warnings) for e in item.iterfind(C + "base")
            ]
        elif item.tag == M + "colorgroup":
            palettes[key] = [
                _hex(e.get("color"), warnings) for e in item.iterfind(M + "color")
            ]
    return _Model(
        root, UNITS[root.get("unit", "millimeter")], objects, palettes, meshes
    )


def _metadata(element):
    return {
        e.get("key"): e.get("value")
        for e in element.iterfind("metadata")
        if e.get("key") in {"name", "extruder"} and e.get("value") is not None
    }


def _published_colors(root):
    if root.findtext(C + 'metadata[@name="orca_published"]') != "1":
        return None
    payload = root.findtext(C + 'metadata[@name="orca_published_config"]') or ""
    for line in payload.splitlines():
        key, sep, values = line.partition("=")
        if sep and key.strip() == "filament_colour":
            _check_source_palette_size(values.count(";") + 1)
            return [color.strip().strip('"') for color in values.split(";")]
    return None


def _check_source_palette_size(count):
    if count > MAX_SOURCE_PALETTE:
        raise _InputError(f"Source filament palette exceeds the {MAX_SOURCE_PALETTE}-entry limit")


def _slicer_settings(package, warnings):
    palette = []
    objects = {}
    path = "Metadata/project_settings.config"
    if path in package.names:
        settings = json.loads(package.read(path, 4 * MIB))
        if not isinstance(settings, dict):
            raise _InputError("Invalid slicer project settings")
        colors = settings.get("filament_colour", [])
        if not isinstance(colors, list):
            raise _InputError("Invalid slicer filament palette")
        _check_source_palette_size(len(colors))
        palette = [_hex(value, warnings) for value in colors]
    path = "Metadata/model_settings.config"
    if path in package.names:
        settings = package.xml(path, 4 * MIB)
        for obj in settings.iterfind("object"):
            parts = {}
            for part in obj.iterfind("part"):
                parts[part.get("id")] = {
                    **_metadata(part),
                    "subtype": part.get("subtype"),
                }
            meta = _metadata(obj)
            if obj.find("volume") is not None:
                warnings.add(
                    "Legacy volume assignments are unsupported. Their colors are unresolved."
                )
                meta["legacy"] = True
            objects[obj.get("id")] = (meta, parts)
    return palette, objects


def _transform(element, unit):
    matrix = np.eye(4)
    if "transform" in element.attrib:
        fields = element.get("transform").split(maxsplit=12)
        if len(fields) != 12:
            raise _InputError("Invalid 3MF affine transform")
        values = [float(v) for v in fields]
        if not np.isfinite(values).all():
            raise _InputError("Invalid 3MF affine transform")
        matrix[:, :3] = np.reshape(values, (4, 3))
        matrix[3, :3] *= unit
    return matrix


def _paint_slot(code):
    # A whole-face leaf has zero split bits. Extended states append 4-bit groups.
    if code in {"0", "4", "8"}:
        return int(code) // 4
    if len(code) <= 32 and re.fullmatch(r"[0-9A-E]F*C", code):
        return 3 + 15 * (len(code) - 2) + int(code[0], 16)
    return None


def _paint_tree(code):
    """Decode one reversed nibble stream into barycentric vertices and leaf states."""
    if len(code) > 8192 or not re.fullmatch(r"[0-9A-F]+", code):
        return None
    stream = iter(int(ch, 16) for ch in reversed(code))
    vertices = [np.array(v, dtype=float) for v in np.eye(3)]
    leaves = []

    def midpoint(a, b):
        vertices.append((vertices[a] + vertices[b]) * 0.5)
        return len(vertices) - 1

    def visit(triangle, depth):
        if depth > 32:
            raise ValueError
        nibble = next(stream)
        splits, side = nibble & 3, nibble >> 2
        if not splits:
            slot = side
            if slot == 3:
                extension = next(stream)
                while extension == 15:
                    slot += 15
                    extension = next(stream)
                slot += extension
            leaves.append((triangle, slot))
            return
        if side >= 3 or (splits == 3 and side):
            raise ValueError
        a, b, c = triangle[side:] + triangle[:side]
        if splits == 1:
            bc = midpoint(b, c)
            children = [(a, b, bc), (bc, c, a)]
        elif splits == 2:
            ab, ca = midpoint(a, b), midpoint(c, a)
            children = [(a, ab, ca), (ab, b, ca), (b, c, ca)]
        else:
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            children = [(a, ab, ca), (ab, b, bc), (bc, c, ca), (ab, bc, ca)]
        for child in reversed(children):
            visit(child, depth + 1)

    try:
        visit((0, 1, 2), 0)
    except (StopIteration, ValueError):
        return None
    if next(stream, None) is not None:
        return None
    return (
        np.array(vertices[3:]),
        [leaf for leaf, _ in leaves],
        [slot for _, slot in leaves],
    )


def _cluster(points, triangles, colors, budget):
    """Group nearby vertices in a grid until the placed preview fits the display budget."""
    extent = np.ptp(points, axis=0).max()
    if extent <= 0:
        return points[:1], np.empty((0, 3), dtype=int), colors[:0]
    origin = points.min(axis=0)
    divisions = max(2, int(budget**0.5))
    while True:
        cells = np.floor(((points - origin) / extent) * divisions).astype(np.int64)
        width = divisions + 1
        ids = (cells[:, 0] * width + cells[:, 1]) * width + cells[:, 2]
        _, remap = np.unique(ids, return_inverse=True)
        remap = remap.reshape(-1)
        mapped = remap[triangles]
        keep = (
            (mapped[:, 0] != mapped[:, 1])
            & (mapped[:, 1] != mapped[:, 2])
            & (mapped[:, 2] != mapped[:, 0])
        )
        count = np.count_nonzero(keep)
        if count <= budget or divisions == 1:
            totals = np.bincount(remap)
            centers = np.column_stack(
                [np.bincount(remap, weights=v) / totals for v in points.T]
            )
            kept = np.flatnonzero(keep)
            if len(kept) > budget:
                # Coplanar duplicates can survive every grid resolution.
                kept = kept[np.linspace(0, len(kept) - 1, budget, dtype=int)]
            return centers, mapped[kept], colors[kept]
        divisions = max(1, int(divisions * min(0.8, (budget / count) ** 0.5)))


class _Preview:
    def __init__(self, package, simplify, plate=None):
        self.plate = plate
        self.simplify = simplify
        self.package = package
        self.warnings = set()
        self.models = {}
        self.palette, self.settings = _slicer_settings(package, self.warnings)
        self.meshes = []
        self.targets = {}
        self.plate_bounds = (
            np.array([[np.inf, np.inf], [-np.inf, -np.inf]])
            if plate is not None else None
        )
        self.vertex_count = self.triangle_count = self.instance_count = 0

    def model(self, path):
        if path not in self.models:
            self.models[path] = _model(self.package, path, self.warnings)
        return self.models[path]

    def material(self, model, obj, props, slot, meta):
        if meta.get("legacy"):
            return None
        if slot is None:
            slot = int(meta.get("extruder") or 0)
        if slot:
            return self.palette[slot - 1] if 1 <= slot <= len(self.palette) else None
        pid, first, second, third = props
        pid = pid if pid is not None else obj.get("pid")
        if pid is not None:
            group = model.palettes.get(pid)
            if group is None:
                self.warnings.add(
                    "An unsupported material or texture is shown in gray and excluded from targets."
                )
                return None
            first = first if first is not None else obj.get("pindex")
            if first is None:
                return None
            if any(p is not None and p != first for p in (second, third)):
                self.warnings.add(
                    "Vertex color gradients are approximated using the first vertex color."
                )
            index = int(first)
            return group[index] if 0 <= index < len(group) else None
        return self.palette[0] if len(self.palette) == 1 else None

    def checked_mesh(self, model, mesh, placement):
        geometry = model.meshes.get(mesh)
        if geometry is None or not geometry.points or not geometry.faces:
            raise _InputError("A 3MF mesh has no vertices or triangles")
        points = np.frombuffer(geometry.points, dtype=np.float64).reshape(-1, 3)
        triangles = np.frombuffer(geometry.faces, dtype=np.int32).reshape(-1, 3)
        if triangles.min() < 0 or triangles.max() >= len(points):
            raise _InputError("Triangle refers to a missing vertex")
        self.vertex_count += len(points)
        self.triangle_count += len(triangles)
        self.check_geometry_budget()
        points = (points * model.unit) @ placement[:3, :3] + placement[3, :3]
        if not np.isfinite(points).all() or np.max(np.abs(points)) > 1e12:
            raise _InputError("Mesh coordinates exceed the preview range")
        return geometry, points, triangles

    def mesh(self, model, obj, mesh, placement, meta):
        geometry, points, triangles = self.checked_mesh(model, mesh, placement)
        groups = np.frombuffer(geometry.face_groups, dtype=np.uint16)
        order = np.argsort(groups, kind="stable")
        boundaries = np.r_[0, np.cumsum(np.bincount(groups))]
        # Zero is reserved for an unresolved color, even if a real material is gray.
        colors = {None: 0}
        group_colors = np.zeros(len(geometry.groups), dtype=np.int32)
        split_groups = np.zeros(len(geometry.groups), dtype=bool)
        extra_points, extra_triangles, extra_colors = [], [], []
        vertex_offset = len(points)

        for key, group in geometry.groups.items():
            *props, paint = key

            def color_id(slot, props=props):
                rgb = self.material(model, obj, props, slot or None, meta)
                return colors.setdefault(rgb, len(colors))

            state = _paint_slot(paint) if paint else 0
            if state is not None:
                group_colors[group] = color_id(state)
                continue
            tree = _paint_tree(paint)
            if tree is None:
                self.warnings.add(
                    "Unrecognized filament paint is shown in gray and excluded from targets."
                )
                continue
            weights, leaves, slots = tree
            if len(leaves) == 1:
                group_colors[group] = color_id(slots[0])
                continue
            indices = order[boundaries[group] : boundaries[group + 1]]
            parents = triangles[indices]
            self.vertex_count += len(weights) * len(parents)
            self.triangle_count += (len(leaves) - 1) * len(parents)
            self.check_geometry_budget()
            new_points = (weights @ points[parents]).reshape(-1, 3)
            new_ids = np.arange(
                vertex_offset, vertex_offset + len(new_points), dtype=np.int32
            ).reshape(len(parents), -1)
            lookup = np.column_stack((parents, new_ids))
            extra_points.append(new_points)
            extra_triangles.append(lookup[:, leaves].reshape(-1, 3))
            extra_colors.append(
                np.tile([color_id(slot) for slot in slots], len(parents))
            )
            vertex_offset += len(new_points)
            split_groups[group] = True

        face_colors = group_colors[groups]
        if extra_triangles:
            keep = ~split_groups[groups]
            triangles = np.concatenate([triangles[keep], *extra_triangles])
            points = np.concatenate([points, *extra_points])
            face_colors = np.concatenate([face_colors[keep], *extra_colors])
        if np.linalg.det(placement[:3, :3]) < 0:
            triangles = triangles[:, [0, 2, 1]]
        sums = np.zeros(len(colors))
        for start in range(0, len(triangles), 32768):
            batch = slice(start, start + 32768)
            placed = points[triangles[batch]]
            if self.plate_bounds is not None:
                xy = placed[:, :, :2]
                self.plate_bounds[0] = np.minimum(self.plate_bounds[0], xy.min(axis=(0, 1)))
                self.plate_bounds[1] = np.maximum(self.plate_bounds[1], xy.max(axis=(0, 1)))
            a, b, c = placed.transpose(1, 0, 2)
            areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) * 0.5
            sums += np.bincount(
                face_colors[batch], weights=areas, minlength=len(colors)
            )
        counts = np.bincount(face_colors, minlength=len(colors))
        if counts[0]:
            self.warnings.add(
                "Faces without a resolved color are shown in gray and excluded from targets."
            )
        for rgb, index in colors.items():
            if rgb is not None and counts[index]:
                target = self.targets.setdefault(
                    rgb, {"hex": rgb, "triangle_count": 0, "area": 0.0}
                )
                target["area"] += float(sums[index])
                target["triangle_count"] += int(counts[index])
        if len(self.targets) > MAX_TARGETS:
            raise _InputError(
                "Model has too many distinct target colors for this preview"
            )
        name = meta.get("name") or obj.get("name") or f"Object {obj.get('id')}"
        self.meshes.append((name[:256], points, triangles, face_colors, list(colors)))

    def check_geometry_budget(self):
        if self.vertex_count > MAX_VERTICES or self.triangle_count > MAX_TRIANGLES:
            raise _InputError("Placed geometry exceeds the preview mesh limit")

    def display_meshes(self):
        meshes = []
        for name, points, triangles, face_colors, palette in self.meshes:
            if self.simplify and self.triangle_count > PREVIEW_TRIANGLES:
                budget = max(
                    16, round(PREVIEW_TRIANGLES * len(triangles) / self.triangle_count)
                )
                if len(triangles) > budget:
                    points, triangles, face_colors = _cluster(
                        points, triangles, face_colors, budget
                    )
                    self.warnings.add(
                        "Preview geometry was simplified. Target areas use the full-resolution mesh."
                    )
            if self.simplify:
                # Prune unreferenced input and collapsed display vertices before serializing.
                used, remap = np.unique(triangles.ravel(), return_inverse=True)
                triangles = remap.reshape(-1, 3)
                points = np.round(points[used], 7)
            meshes.append(
                {
                    "name": name,
                    "vertices": points.tolist(),
                    "triangles": triangles.tolist(),
                    "colors": [palette[i] or UNASSIGNED for i in face_colors],
                }
            )
        return meshes

    def place(self, path, object_id, placement, ancestry, object_meta, parts):
        key = (path, object_id)
        self.instance_count += 1
        if (
            key in ancestry
            or len(ancestry) >= 32
            or self.instance_count > MAX_INSTANCES
        ):
            raise _InputError("Cyclic or excessively complex component structure")
        part = parts.get(object_id, {})
        if part.get("subtype") == "negative_part":
            model = self.model(path)
            obj = model.objects.get(object_id)
            mesh = obj.find(C + "mesh") if obj is not None else None
            if mesh is None:
                raise _InputError("Negative parts must reference a valid mesh")
            self.checked_mesh(model, mesh, placement)
            self.warnings.add(NEGATIVE_WARNING)
            return
        if part.get("subtype") not in (None, "normal_part"):
            self.warnings.add(
                "Slicer modifiers and negative volumes are omitted. Boolean cutouts are not applied."
            )
            return
        meta = {**object_meta, **part}
        if part.get("extruder") == "0":
            meta["extruder"] = object_meta.get("extruder")
        model = self.model(path)
        obj = model.objects.get(object_id)
        if obj is None:
            raise _InputError("Build or component references an unknown object")
        mesh = obj.find(C + "mesh")
        if mesh is not None:
            self.mesh(model, obj, mesh, placement, meta)
            return
        components = obj.find(C + "components")
        if components is None:
            raise _InputError("Object has no supported mesh or components")
        for ref in components.iterfind(C + "component"):
            child_path = (
                _part_path(ref.get(P + "path"), path)
                if P + "path" in ref.attrib
                else path
            )
            self.place(
                child_path,
                ref.attrib["objectid"],
                _transform(ref, model.unit) @ placement,
                ancestry | {key},
                meta,
                parts,
            )

    def run(self):
        path = self.package.root_model()
        model = self.model(path)
        if not self.palette:
            self.palette = [
                _hex(c, self.warnings) for c in _published_colors(model.root) or []
            ]
        selected = None
        if self.plate is not None:
            from .plates import select_plate
            selected = select_plate(self.package, model.root, self.plate).indices
        for index, item in enumerate(model.root.iterfind(C + "build/" + C + "item")):
            if selected is not None and index not in selected:
                continue
            if item.get("printable", "1").lower() in {"false", "0"}:
                continue
            item_path = (
                _part_path(item.get(P + "path"), path)
                if P + "path" in item.attrib
                else path
            )
            key = item.attrib["objectid"]
            meta, parts = self.settings.get(key, ({}, {}))
            self.place(item_path, key, _transform(item, model.unit), set(), meta, parts)
        if not self.meshes:
            raise _InputError("No printable mesh instances in the 3MF build")
        name = model.root.findtext(C + 'metadata[@name="Title"]')
        scene = {
            "name": (name or "").strip()[:256] or None,
            "meshes": self.display_meshes(),
            "targets": sorted(self.targets.values(), key=lambda t: -t["area"]),
            "warnings": sorted(self.warnings),
        }
        if self.plate_bounds is not None:
            scene["selected_plate"] = self.plate
            scene["plate_bounds"] = self.plate_bounds.tolist()
        return scene


def read_3mf(data: bytes, *, simplify: bool = True, plate: int | None = None) -> dict:
    """Resolve placed meshes, per-triangle RGB and target surface areas in mm²."""
    if len(data) > MAX_UPLOAD:
        raise _InputError(f"3MF upload exceeds {MAX_UPLOAD // MIB} MiB")
    # Bound central-directory allocation before ZipFile creates its entry objects.
    if data.count(b"PK\x01\x02") > 4096:
        raise _InputError("3MF package has too many ZIP entries")
    try:
        with (
            ZipFile(io.BytesIO(data)) as archive,
            np.errstate(over="ignore", invalid="ignore"),
        ):
            return _Preview(_Package(archive), simplify, plate).run()
    except _InputError:
        raise
    except (
        BadZipFile,
        zlib.error,
        EOFError,
        KeyError,
        OverflowError,
        RecursionError,
        ET.XMLSyntaxError,
        ValueError,
        NotImplementedError,
    ) as exc:
        raise _InputError("Invalid or unsupported 3MF package data") from exc
