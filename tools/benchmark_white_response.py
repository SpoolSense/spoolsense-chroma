"""Fit a white response factor to development sidewall photos.

Input JSON uses schema_version 1, a one-based white_slot, a palette of
{slot, hex} entries, and groups with id, white_td_mm, and samples. Each
sample contains sample_id, partner_slot, white_fraction, and camera_rgb.
Camera RGB values are white-normalized photo estimates on a 0–255 scale.
Each group describes one white spool and includes at least three nonwhite
partners. Include mixtures only. Pure colors enter through the palette.
"""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

import numpy as np
from colour.models import eotf_inverse_sRGB, eotf_sRGB

from spoolsense_chroma.colors import SRGB, hex_to_srgb

FACTOR_GRID = np.geomspace(0.02, 2.0, 1001)
BASELINE_INDEX = int(np.argmin(np.abs(FACTOR_GRID - 1.0)))
FACTOR_GRID[BASELINE_INDEX] = 1.0


class Sample(NamedTuple):
    id: str
    partner_slot: int
    white_fraction: float
    camera_rgb: tuple[float, float, float]


class Group(NamedTuple):
    id: str
    white_td_mm: float
    samples: list[Sample]


def _object(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")  # noqa: TRY004 (invalid JSON schema)
    return value


def _array(value: object, label: str) -> list:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a nonempty array")
    return value


def _name(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _number(value: object, label: str) -> float:
    try:
        if type(value) in (int, float) and math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{label} must be a finite number")


def _slot(value: object, slot_count: int, label: str) -> int:
    if type(value) is not int or not 1 <= value <= slot_count:
        raise ValueError(f"{label} must identify a palette slot")
    return value


def _partner_slot(value: object, slot_count: int, white_slot: int, label: str) -> int:
    slot = _slot(value, slot_count, label)
    if slot == white_slot:
        raise ValueError(f"{label} must be distinct from white_slot")
    return slot


def _read_palette(value: object) -> list[SRGB]:
    entries = _array(value, "palette")
    colors = {}
    for entry in entries:
        row = _object(entry, "palette entry")
        slot = _slot(row.get("slot"), len(entries), "palette entry slot")
        if slot in colors:
            raise ValueError(f"palette has duplicate slot {slot}")
        label = f"palette slot {slot} hex"
        try:
            colors[slot] = hex_to_srgb(_name(row.get("hex"), label))
        except ValueError as error:
            raise ValueError(f"{label} must be a six-digit hex color") from error
    return [colors[slot] for slot in range(1, len(entries) + 1)]


def _read_sample(value: object, slot_count: int, white_slot: int) -> Sample:
    row = _object(value, "sample")
    sample_id = _name(row.get("sample_id"), "sample_id")
    partner_slot = _partner_slot(
        row.get("partner_slot"), slot_count, white_slot, f"{sample_id} partner_slot"
    )
    fraction = _number(row.get("white_fraction"), f"{sample_id} white_fraction")
    if not 0 < fraction < 1:
        raise ValueError(f"{sample_id} white_fraction must be strictly between 0 and 1")
    label = f"{sample_id} camera_rgb"
    rgb = _array(row.get("camera_rgb"), label)
    if len(rgb) != 3:
        raise ValueError(f"{label} must contain three channels")
    red, green, blue = (_number(channel, label) for channel in rgb)
    if not all(0 <= channel <= 255 for channel in (red, green, blue)):
        raise ValueError(f"{label} channels must be between 0 and 255")
    return Sample(sample_id, partner_slot, fraction, (red, green, blue))


def _read_group(value: object, slot_count: int, white_slot: int) -> Group:
    row = _object(value, "group")
    group_id = _name(row.get("id"), "group id")
    td = _number(row.get("white_td_mm"), f"{group_id} white_td_mm")
    if td < 0:
        raise ValueError(f"{group_id} white_td_mm must be nonnegative")
    samples = [
        _read_sample(sample, slot_count, white_slot)
        for sample in _array(row.get("samples"), f"{group_id} samples")
    ]
    if len({sample.id for sample in samples}) != len(samples):
        raise ValueError(f"{group_id} has duplicate sample IDs")
    if len({sample.partner_slot for sample in samples}) < 3:
        raise ValueError(f"{group_id} must have at least three distinct partner slots")
    return Group(group_id, td, samples)


def _predict(white_root, partner_roots, white_fraction, factor) -> np.ndarray:
    white_share = np.asarray(white_fraction) * factor
    white_weight = white_share / (white_share + (1 - white_fraction))
    roots = partner_roots + white_weight[..., None] * (white_root - partner_roots)
    return np.clip(eotf_inverse_sRGB(roots**3), 0, 1) * 255


def predict_rgb(
    palette: list[dict],
    white_slot: int,
    partner_slot: int,
    white_fraction: float,
    factor: float,
) -> tuple[float, float, float]:
    """Return encoded RGB on a 0–255 scale using the benchmark's palette format."""
    colors = _read_palette(palette)
    white_slot = _slot(white_slot, len(colors), "white_slot")
    partner_slot = _partner_slot(partner_slot, len(colors), white_slot, "partner_slot")
    fraction = _number(white_fraction, "white_fraction")
    if not 0 <= fraction <= 1:
        raise ValueError("white_fraction must be between 0 and 1")
    factor = _number(factor, "factor")
    if factor <= 0:
        raise ValueError("factor must be positive")
    white = colors[white_slot - 1]
    partner = colors[partner_slot - 1]
    if fraction in (0, 1):
        red, green, blue = white if fraction == 1 else partner
        return red * 255, green * 255, blue * 255
    white_root, partner_root = np.cbrt(eotf_sRGB([white, partner]))
    red, green, blue = _predict(white_root, partner_root, fraction, factor)
    return float(red), float(green), float(blue)


def _scores(squared: np.ndarray, factor_index: int) -> dict:
    return {
        "sample_count": squared.shape[1],
        "rmse": math.sqrt(np.mean(squared[factor_index])),
        "baseline_rmse": math.sqrt(np.mean(squared[BASELINE_INDEX])),
    }


def _fit(squared: np.ndarray) -> int:
    losses = np.mean(squared, axis=1)
    best = int(np.argmin(losses))
    return BASELINE_INDEX if losses[BASELINE_INDEX] == losses[best] else best


def _fit_report(squared: np.ndarray, factor_index: int) -> dict:
    return {
        "factor": float(FACTOR_GRID[factor_index]),
        "at_grid_boundary": factor_index in (0, len(FACTOR_GRID) - 1),
        **_scores(squared, factor_index),
    }


def _score_group(
    group: Group, palette_roots: np.ndarray, white_slot: int, black_slot: int | None
) -> dict:
    partners = np.array([sample.partner_slot for sample in group.samples])
    fractions = np.array([sample.white_fraction for sample in group.samples])
    observed = np.array([sample.camera_rgb for sample in group.samples])
    predicted = _predict(
        palette_roots[white_slot - 1],
        palette_roots[partners - 1],
        fractions,
        FACTOR_GRID[:, None],
    )
    squared = np.mean((predicted - observed) ** 2, axis=2)
    folds = []
    held_errors = np.empty(len(group.samples))
    without_black = None
    for partner_slot in sorted(set(partners.tolist())):
        held = partners == partner_slot
        training_squared = squared[:, ~held]
        factor_index = _fit(training_squared)
        held_errors[held] = squared[factor_index, held]
        fold = {
            "partner_slot": partner_slot,
            "fit": _fit_report(training_squared, factor_index),
            "held": _scores(squared[:, held], factor_index),
        }
        folds.append(fold)
        if partner_slot == black_slot:
            without_black = fold
    return {
        "id": group.id,
        "white_td_mm": group.white_td_mm,
        "white_fraction_range": [float(fractions.min()), float(fractions.max())],
        "fit": _fit_report(squared, _fit(squared)),
        "leave_one_partner_out": {
            "sample_count": len(group.samples),
            "rmse": math.sqrt(np.mean(held_errors)),
            "baseline_rmse": math.sqrt(np.mean(squared[BASELINE_INDEX])),
            "folds": folds,
        },
        "without_black": without_black,
    }


def benchmark(data: object, black_slot: int | None = 4) -> dict:
    """Fit each white spool separately and evaluate held-out partner families."""
    dataset = _object(data, "dataset")
    version = dataset.get("schema_version")
    if type(version) is not int or version != 1:
        raise ValueError("schema_version must be 1")
    colors = _read_palette(dataset.get("palette"))
    white_slot = _slot(dataset.get("white_slot"), len(colors), "white_slot")
    if black_slot is not None:
        if type(black_slot) is not int or black_slot < 1:
            raise ValueError("black_slot must be a positive slot number")
        if black_slot > len(colors) or black_slot == white_slot:
            black_slot = None
    groups = [
        _read_group(group, len(colors), white_slot)
        for group in _array(dataset.get("groups"), "groups")
    ]
    if len({group.id for group in groups}) != len(groups):
        raise ValueError("dataset has duplicate group IDs")
    palette_roots = np.cbrt(eotf_sRGB(colors))
    return {
        "schema_version": 1,
        "white_slot": white_slot,
        "black_slot": black_slot,
        "metric": "Pooled RMSE over samples and encoded camera RGB channels on a 0–255 scale",
        "observations": "White-normalized camera RGB estimates from sidewall photos",
        "model": "Experimental Yule–Nielsen n=3 with an empirical per-spool white factor. White TD is metadata only.",
        "scope": "Extrapolation beyond the sampled white fractions is unvalidated.",
        "factor_grid": {
            "minimum": float(FACTOR_GRID[0]),
            "maximum": float(FACTOR_GRID[-1]),
            "points": len(FACTOR_GRID),
            "spacing": "Logarithmic with the closest point to 1 replaced by 1",
            "baseline": 1.0,
        },
        "groups": [
            _score_group(group, palette_roots, white_slot, black_slot)
            for group in groups
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", type=Path, help="JSON with palette and camera RGB samples"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="Path for the JSON report"
    )
    parser.add_argument(
        "--black-slot", type=int, default=4, help="Black palette slot (default 4)"
    )
    args = parser.parse_args()
    try:
        contents = args.input.read_bytes()
        if args.output.exists() and args.output.samefile(args.input):
            raise ValueError("output must be a different file from input")
        report = benchmark(json.loads(contents), black_slot=args.black_slot)
        report["input_sha256"] = sha256(contents).hexdigest()
        report["code_sha256"] = sha256(Path(__file__).read_bytes()).hexdigest()
        args.output.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
