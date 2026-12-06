"""Fixed, brand-independent targets for the default visual color comparison."""

from functools import lru_cache

from .swatches import swatch_3mf

REFERENCE_TITLE = "Chroma color reference"
REFERENCE_FILENAME = "chroma-color-reference.3mf"
# Fixed screening targets, not measurements or guaranteed printable gamut points.
# See docs/color-reference.md for the selection and limits of the comparison.
REFERENCE_COLORS = (
    ("Cyan", "#159EBB"),
    ("Yellow", "#E8C839"),
    ("Magenta", "#C43F83"),
    ("Black", "#000000"),
    ("White", "#FFFFFF"),
    ("Red", "#E53935"),
    ("Green", "#43A047"),
    ("Blue", "#3949AB"),
    ("Orange", "#FB8C00"),
    ("Purple", "#8E24AA"),
    ("Light pink", "#F4B6C2"),
    ("Gray", "#808080"),
    ("Teal", "#398F89"),
    ("Brown", "#865D43"),
    ("Light gray", "#BFBFBF"),
    ("Dark gray", "#505050"),
)


def reference_description() -> dict:
    return {
        "title": REFERENCE_TITLE,
        "height_mm": 7.2,
        "columns": 4,
        "rows": 4,
        "footprint_mm": [80, 80],
        "base_color": "#FFFFFF",
        "number_color": "#000000",
        "tiles": [
            {"number": i + 1, "name": name, "hex": color}
            for i, (name, color) in enumerate(REFERENCE_COLORS)
        ],
    }


@lru_cache(maxsize=1)
def reference_3mf() -> bytes:
    return swatch_3mf(
        [color for _, color in REFERENCE_COLORS],
        title=REFERENCE_TITLE,
        names=[name for name, _ in REFERENCE_COLORS],
        columns=4,
        shared_base=True,
    )


def annotate_reference(data: bytes, scene: dict) -> dict:
    """Annotate the exact supplied reference; never infer identity from colors alone."""
    if data == reference_3mf():
        description = reference_description()
        scene["reference_test"] = description
        order = {tile["hex"]: tile["number"] for tile in description["tiles"]}
        scene["targets"].sort(key=lambda target: order[target["hex"]])
    return scene
