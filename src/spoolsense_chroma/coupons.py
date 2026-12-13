"""Export the fitted Nix coupon with a selected physical recipe."""

import io
import json
import xml.etree.ElementTree as ET
from importlib.resources import files
from zipfile import ZIP_DEFLATED, ZipFile

from .reader import CORE
from .writer import MODEL, SETTINGS, convert_3mf

# Match hardware/nix-fixture/README.md. The measuring face stays vertical.
COUPON_SETTINGS = {
    "layer_height": "0.2", "initial_layer_print_height": "0.2",
    "wall_loops": "3", "sparse_infill_density": "100%",
    "sparse_infill_pattern": "rectilinear", "seam_position": "back",
    "brim_type": "outer_only", "brim_width": "5",
    "ironing_type": "no ironing", "fuzzy_skin": "none", "enable_support": "0",
}


def _colored_coupon(color):
    """Keep the original cut corner, engraved C001 ID, and upright placement."""
    template = files("spoolsense_chroma").joinpath("nix-coupon.3mf").read_bytes()
    output = io.BytesIO()
    with ZipFile(io.BytesIO(template)) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
        model = ET.fromstring(source.read(MODEL))
        resources = model.find(f"{{{CORE}}}resources")
        material_id = str(max(int(item.attrib["id"]) for item in resources) + 1)
        materials = ET.SubElement(resources, f"{{{CORE}}}basematerials", id=material_id)
        ET.SubElement(materials, f"{{{CORE}}}base", name=f"Coupon {color}", displaycolor=color + "FF")
        for obj in resources.findall(f"{{{CORE}}}object"):
            obj.set("pid", material_id)
            obj.set("pindex", "0")
            obj.set("name", f"Coupon {color}")
        for path in (MODEL, "_rels/.rels", "[Content_Types].xml"):
            target.writestr(path, ET.tostring(model) if path == MODEL else source.read(path))
    return output.getvalue()


def coupon_download(filaments, recipes, targets, *, target, mix_model, prediction,
                    response_profile=None, print_context=None):
    if len(targets) != 1 or len(recipes) != 1:
        raise ValueError("Choose one recipe for a fixture coupon")
    coupon_settings = {**COUPON_SETTINGS,
                       "sparse_infill_pattern": "zig-zag" if target == "bambu" else "rectilinear"}
    converted = convert_3mf(
        _colored_coupon(targets[0]), filaments, recipes, targets, target=target,
        prediction=prediction, mix_model=mix_model, response_profile=response_profile,
        print_context=print_context,
    )
    output = io.BytesIO()
    with ZipFile(io.BytesIO(converted)) as source, ZipFile(output, "w", ZIP_DEFLATED) as result:
        for entry in source.infolist():
            content = source.read(entry.filename)
            if entry.filename == SETTINGS:
                settings = json.loads(content)
                settings.update(coupon_settings)
                changed = settings["different_settings_to_system"]
                changed[0] = ";".join([changed[0], *coupon_settings])
                content = json.dumps(settings).encode()
            elif entry.filename == MODEL and target == "orca":
                model = ET.fromstring(content)
                metadata = {node.get("name"): node for node in model.findall(f"{{{CORE}}}metadata")}
                keys = metadata["orca_published_keys"]
                keys.text = json.dumps([*json.loads(keys.text), *coupon_settings])
                config = metadata["orca_published_config"]
                config.text += "".join(f"{key} = {value}\n" for key, value in coupon_settings.items())
                content = ET.tostring(model)
            result.writestr(entry.filename, content)
    return output.getvalue(), f"chroma-coupon-{targets[0][1:]}.3mf"
