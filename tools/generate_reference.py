"""Regenerate the universal reference archive and numbered keys from fixed targets."""

import json
from pathlib import Path

from spoolsense_chroma.reference import (
    REFERENCE_FILENAME,
    reference_3mf,
    reference_description,
)


def main():
    folder = Path(__file__).resolve().parents[1] / "examples" / "color-test"
    folder.mkdir(parents=True, exist_ok=True)
    data = reference_3mf()
    (folder / REFERENCE_FILENAME).write_bytes(data)
    # Preserve the previous download path while replacing its outdated geometry.
    (folder / "chroma-cmykw-test-rack.3mf").write_bytes(data)
    description = reference_description()
    (folder / "color-key.json").write_text(json.dumps(description, indent=2) + "\n")
    lines = [
        "Chroma color reference — 16 fixed sRGB targets",
        "",
        "80 x 80 mm footprint; four rows of four towers on one shared base.",
        "White base: 80 x 80 x 1.2 mm. Each upright tower: 8 x 8 x 6 mm.",
        "Total height: 7.2 mm. Raised black numbers identify the colored towers.",
        "Rows from front (low Y) to back: 1–4, 5–8, 9–12, 13–16.",
        "",
        *[
            f"{t['number']:2d}  {t['name']:12s} {t['hex']}"
            for t in description["tiles"]
        ],
        "",
        "Upload this 3MF to Chroma or choose Load color test. Configure your actual",
        "filaments and download the converted 3MF for your slicer. Check physical",
        "slot mapping, nozzle/process settings, bed placement and sliced preview.",
        "All targets are converted normally: no brand, printer, or slot is assumed.",
        "Black and white are target endpoints, not forced single-filament controls.",
        "The original target is a digital color; a filament palette may not match it.",
        "",
        "Keep the towers upright. Inspect their vertical faces under consistent",
        "lighting at the same viewing distance. Do not judge blends only from the top.",
        "The base and numbers use the same white and black targets as towers 5 and 4.",
        "This is a custom visual screening print, not a certified color standard,",
        "physical swatch measurement or automatic calibration of your printer.",
        "Physical printing of this revision has not yet been verified.",
        "",
        "Original project geometry, distributed under GPL-3.0-only.",
        "",
    ]
    (folder / "color-key.txt").write_text("\n".join(lines))
    print(f"Wrote {REFERENCE_FILENAME} and numbered keys to {folder}")


if __name__ == "__main__":
    main()
