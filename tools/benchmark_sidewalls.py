"""Compare fixed filament mixing models against development sidewall photos.

Input is JSON with schema_version 1 and views of each plate (A, B, or C).
Each view contains its id, plate, scanner filaments (slot, hex, td_mm), and
samples (sample_id, physical_slots, ratios, camera_hex). Use null for unknown TD.
Each physical slot needs a pure sample in every view. The white anchor defaults
to physical slot 5. Supply --white-slot to use a different slot in every view.
Use --black-slot (default 4) for comparisons with and without black filament.

Errors are RMSE over encoded camera RGB channels on a 0–255 scale. White
normalization divides linear sRGB by the photographed pure white and clips
overflow. Both comparisons are photo diagnostics. The aggregate weights plates
equally and averages the views within each plate.
"""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path
from statistics import fmean
from typing import NamedTuple

import numpy as np
from colour.models import eotf_inverse_sRGB, eotf_sRGB

from spoolsense_chroma.colors import (
    SRGB,
    hex_to_srgb,
    lab_to_srgb,
    srgb_to_hex,
    srgb_to_lab,
)
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.td_mixing import PredictionSettings, TDSidewallMixingModel

MODEL_NAMES = (
    "linear_n1",
    "yule_nielsen_n3",
    "power_n4",
    "power_n6",
    "td_experimental",
    "lightness_proxy",
)
BASELINE_INDEX = MODEL_NAMES.index("yule_nielsen_n3")
TD_INDEX = MODEL_NAMES.index("td_experimental")
TREATMENTS = ("raw", "white_normalized")
PALETTES = ("scanner", "camera_anchors")
STRATA = ("with_black", "without_black")


class Sample(NamedTuple):
    id: str
    slots: tuple[int, ...]
    weights: tuple[float, ...]
    camera: SRGB


class View(NamedTuple):
    id: str
    plate: str
    scanner: list[SRGB]
    td_mm: list[float | None]
    samples: list[Sample]
    source_sha256: str | None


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


def _amount(value: object, label: str) -> float:
    try:
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{label} must be finite and nonnegative")


def _rgb(value: object, label: str) -> SRGB:
    try:
        return hex_to_srgb(_name(value, label))
    except ValueError as error:
        raise ValueError(f"{label} must be a six-digit hex color") from error


def _read_sample(value: object, slot_count: int) -> Sample:
    row = _object(value, "sample")
    sample_id = _name(row.get("sample_id"), "sample_id")
    slots = _array(row.get("physical_slots"), f"{sample_id} physical_slots")
    if any(type(slot) is not int or not 1 <= slot <= slot_count for slot in slots):
        raise ValueError(f"{sample_id} uses an unknown physical slot")
    if len(set(slots)) != len(slots):
        raise ValueError(f"{sample_id} has duplicate physical slots")
    ratios = [
        _amount(value, f"{sample_id} ratio")
        for value in _array(row.get("ratios"), f"{sample_id} ratios")
    ]
    if len(ratios) != len(slots) or max(ratios) == 0:
        raise ValueError(f"{sample_id} needs one ratio per slot and a positive total")
    largest = max(ratios)
    scaled = [ratio / largest for ratio in ratios]
    total = math.fsum(scaled)
    normalized = sorted(zip(slots, (ratio / total for ratio in scaled), strict=True))
    active_slots, weights = zip(
        *((slot, weight) for slot, weight in normalized if weight)
    )
    return Sample(
        sample_id,
        active_slots,
        weights,
        _rgb(row.get("camera_hex"), f"{sample_id} camera_hex"),
    )


def _read_view(value: object, white_slot: int, black_slot: int) -> View:
    row = _object(value, "view")
    view_id = _name(row.get("id"), "view id")
    plate = _name(row.get("plate"), f"{view_id} plate")
    if plate not in ("A", "B", "C"):
        raise ValueError(f"{view_id} must use development plate A, B, or C")
    filaments = _array(row.get("filaments"), f"{view_id} filaments")
    slots = {}
    for entry in filaments:
        filament = _object(entry, f"{view_id} filament")
        slot = filament.get("slot")
        if type(slot) is not int or not 1 <= slot <= len(filaments) or slot in slots:
            raise ValueError(
                f"{view_id} filament slots must cover 1 through {len(filaments)} once"
            )
        if "td_mm" not in filament:
            raise ValueError(f"{view_id} slot {slot} needs td_mm (null when unknown)")
        td = filament["td_mm"]
        slots[slot] = (
            _rgb(filament.get("hex"), f"{view_id} slot {slot} hex"),
            None if td is None else _amount(td, f"{view_id} slot {slot} td_mm"),
        )
    if white_slot not in slots:
        raise ValueError(f"{view_id} is missing white slot {white_slot}")
    if black_slot not in slots:
        raise ValueError(f"{view_id} is missing black slot {black_slot}")

    samples = [
        _read_sample(value, len(filaments))
        for value in _array(row.get("samples"), f"{view_id} samples")
    ]
    pure = sorted(sample.slots[0] for sample in samples if len(sample.slots) == 1)
    if pure != sorted(slots):
        raise ValueError(f"{view_id} needs exactly one pure sample per physical slot")
    if len(samples) == len(pure):
        raise ValueError(f"{view_id} needs at least one mixed sample")
    scanner, td_mm = zip(*(slots[slot] for slot in sorted(slots)))
    source = row.get("source_sha256")
    return View(
        view_id,
        plate,
        list(scanner),
        list(td_mm),
        samples,
        source if isinstance(source, str) else None,
    )


def _read_views(data: dict, white_slot: int, black_slot: int) -> list[View]:
    version = data.get("schema_version")
    if type(version) is not int or version != 1:
        raise ValueError("schema_version must be 1")
    if type(white_slot) is not int or white_slot < 1:
        raise ValueError("white_slot must be a positive physical slot number")
    if type(black_slot) is not int or black_slot < 1 or black_slot == white_slot:
        raise ValueError(
            "black_slot must be a positive physical slot number distinct from white_slot"
        )
    views = [
        _read_view(row, white_slot, black_slot)
        for row in _array(data.get("views"), "views")
    ]
    if len({view.id for view in views}) != len(views):
        raise ValueError("dataset has duplicate view IDs")
    recipes = {}
    first_by_plate = {}
    for view in views:
        samples = {sample.id for sample in view.samples}
        if len(samples) != len(view.samples):
            raise ValueError(f"{view.id} has duplicate sample IDs")
        reference = (samples, view.scanner, view.td_mm)
        expected_samples, expected_scanner, expected_td = first_by_plate.setdefault(
            view.plate, reference
        )
        if samples != expected_samples:
            raise ValueError(
                f"{view.id} has inconsistent sample IDs across views of plate {view.plate}"
            )
        if (view.scanner, view.td_mm) != (expected_scanner, expected_td):
            raise ValueError(
                f"{view.id} has an inconsistent scanner palette across views of plate {view.plate}"
            )
        for sample in view.samples:
            plate, slots, weights = recipes.setdefault(
                sample.id, (view.plate, sample.slots, sample.weights)
            )
            if (plate, slots) != (view.plate, sample.slots) or not all(
                math.isclose(first, second)
                for first, second in zip(weights, sample.weights, strict=True)
            ):
                raise ValueError(f"{sample.id} has inconsistent recipes across views")
    return views


def _white_normalize(colors: np.ndarray, white: SRGB) -> tuple[np.ndarray, int]:
    linear_white = eotf_sRGB(white)
    if np.any(linear_white <= 0):
        raise ValueError("white anchor must have a positive value in every channel")
    scaled = eotf_sRGB(colors) / linear_white
    clipped = int(np.count_nonzero(scaled > 1))
    return eotf_inverse_sRGB(np.minimum(scaled, 1)), clipped


def _group_scores(squared: np.ndarray, per_sample: np.ndarray) -> dict:
    difference = per_sample[:, TD_INDEX] - per_sample[:, BASELINE_INDEX]
    rmse = np.sqrt(np.mean(squared, axis=(0, 2))) if len(squared) else None
    tolerance = 1e-9
    return {
        "sample_count": len(squared),
        "rmse": dict(zip(MODEL_NAMES, map(float, rmse), strict=True))
        if rmse is not None
        else None,
        "td_vs_n3": {
            "improved": int(np.count_nonzero(difference < -tolerance)),
            "tied": int(np.count_nonzero(np.abs(difference) <= tolerance)),
            "worse": int(np.count_nonzero(difference > tolerance)),
        },
    }


def _score_palette(
    palette, samples, observed, td_mm, settings, black_slot: int
) -> dict:
    labs = [srgb_to_lab(tuple(rgb)) for rgb in palette]
    linear = eotf_sRGB(palette)
    roots_n4 = linear ** (1 / 4)
    roots_n6 = linear ** (1 / 6)
    baseline = YuleNielsenMixingModel()
    td_model = TDSidewallMixingModel(td_mm, settings)
    predictions = []
    sources = []
    for sample in samples:
        indices = [slot - 1 for slot in sample.slots]
        selected = [labs[index] for index in indices]
        weights = list(sample.weights)
        lightness = [lab.l / 100 for lab in selected]
        mean_lightness = math.sumprod(weights, lightness)
        proxy_weights = [
            weight * (1 + settings.cross_band_fraction * (mean_lightness - value))
            for weight, value in zip(weights, lightness, strict=True)
        ]
        predictions.append(
            [
                eotf_inverse_sRGB(np.clip(weights @ linear[indices], 0, 1)),
                lab_to_srgb(baseline.predict(selected, weights)),
                eotf_inverse_sRGB(np.clip((weights @ roots_n4[indices]) ** 4, 0, 1)),
                eotf_inverse_sRGB(np.clip((weights @ roots_n6[indices]) ** 6, 0, 1)),
                lab_to_srgb(td_model.predict_recipe(selected, indices, weights)),
                lab_to_srgb(baseline.predict(selected, proxy_weights)),
            ]
        )
        sources.append(td_model.source(indices, weights))

    squared = ((np.asarray(predictions) - observed[:, None, :]) * 255) ** 2
    per_sample = np.sqrt(np.mean(squared, axis=2))
    with_black = np.asarray([black_slot in sample.slots for sample in samples])
    return {
        **_group_scores(squared, per_sample),
        "strata": {
            "with_black": _group_scores(squared[with_black], per_sample[with_black]),
            "without_black": _group_scores(
                squared[~with_black], per_sample[~with_black]
            ),
        },
        "samples": [
            {
                "sample_id": sample.id,
                "physical_slots": list(sample.slots),
                "ratios": list(sample.weights),
                "camera_hex": srgb_to_hex(tuple(actual)),
                "prediction_hex": {
                    model: srgb_to_hex(tuple(rgb))
                    for model, rgb in zip(MODEL_NAMES, predicted, strict=True)
                },
                "rmse": dict(zip(MODEL_NAMES, map(float, errors), strict=True)),
                "td_source": source,
            }
            for sample, actual, predicted, errors, source in zip(
                samples, observed, predictions, per_sample, sources, strict=True
            )
        ],
    }


def _score_view(
    view: View, white_slot: int, black_slot: int, settings: PredictionSettings
) -> dict:
    anchor_indices = {
        sample.slots[0]: index
        for index, sample in enumerate(view.samples)
        if len(sample.slots) == 1
    }
    pure = [anchor_indices[slot] for slot in sorted(anchor_indices)]
    mixed = [
        index for index, sample in enumerate(view.samples) if len(sample.slots) > 1
    ]
    samples = [view.samples[index] for index in mixed]
    white = view.samples[anchor_indices[white_slot]].camera
    camera = np.asarray([sample.camera for sample in view.samples])
    try:
        normalized, clipped = _white_normalize(camera, white)
    except ValueError as error:
        raise ValueError(f"{view.id} slot {white_slot} {error}") from error
    treatments = {}
    for treatment, colors in zip(TREATMENTS, (camera, normalized), strict=True):
        treatments[treatment] = {
            name: _score_palette(
                palette, samples, colors[mixed], view.td_mm, settings, black_slot
            )
            for name, palette in zip(
                PALETTES, (view.scanner, colors[pure]), strict=True
            )
        }
    return {
        "id": view.id,
        "plate": view.plate,
        "source_sha256": view.source_sha256,
        "white_anchor_hex": srgb_to_hex(white),
        "white_normalization_clipped_channels": clipped,
        "pure_sample_count": len(pure),
        "mixed_sample_count": len(mixed),
        "treatments": treatments,
    }


def _mean_rmse(metrics: list[dict[str, float]]) -> dict[str, float]:
    return {model: fmean(row[model] for row in metrics) for model in MODEL_NAMES}


def _balanced_scores(by_plate: dict[str, list[dict]]) -> dict:
    plates = {}
    for plate, scores in by_plate.items():
        present = [score for score in scores if score["sample_count"]]
        if present:
            plates[plate] = {
                "view_count": len(present),
                "mean_view_rmse": _mean_rmse([score["rmse"] for score in present]),
                "mean_view_td_improved_fraction": fmean(
                    score["td_vs_n3"]["improved"] / score["sample_count"]
                    for score in present
                ),
            }
    plate_rmse = [plate["mean_view_rmse"] for plate in plates.values()]
    td_fractions = [
        plate["mean_view_td_improved_fraction"] for plate in plates.values()
    ]
    return {
        "plate_count": len(plates),
        "mean_plate_rmse": _mean_rmse(plate_rmse) if plates else None,
        "mean_plate_td_improved_fraction": fmean(td_fractions) if plates else None,
        "plates": plates,
    }


def benchmark(data: object, white_slot: int = 5, black_slot: int = 4) -> dict:
    """Compare fixed predictions to raw and white-normalized camera RGB."""
    dataset = _object(data, "dataset")
    views = _read_views(dataset, white_slot, black_slot)
    statistic = dataset.get("statistic")
    settings = PredictionSettings(
        mode="td-experimental", effective_path_mm=0.2, cross_band_fraction=0.5
    )
    scored = [_score_view(view, white_slot, black_slot, settings) for view in views]
    aggregate = {}
    for treatment in TREATMENTS:
        aggregate[treatment] = {}
        for palette in PALETTES:
            by_plate = {}
            for view in scored:
                by_plate.setdefault(view["plate"], []).append(
                    view["treatments"][treatment][palette]
                )
            aggregate[treatment][palette] = {
                **_balanced_scores(by_plate),
                "strata": {
                    stratum: _balanced_scores(
                        {
                            plate: [score["strata"][stratum] for score in scores]
                            for plate, scores in by_plate.items()
                        }
                    )
                    for stratum in STRATA
                },
            }
    return {
        "schema_version": 1,
        "statistic": statistic if isinstance(statistic, str) else None,
        "metric": "Pooled RMSE over samples and encoded camera RGB channels on a 0–255 scale",
        "aggregation": "Equal weights for plates and for views within each plate. Views may repeat printed samples.",
        "white_slot": white_slot,
        "black_slot": black_slot,
        "td_settings": settings.model_dump(),
        "exploratory_models": {
            "power_n4": "Added as a sensitivity check after inspecting Plate C.",
            "lightness_proxy": "After inspecting Plate C, added a control substituting L*/100 for TD-based transmission.",
        },
        "view_count": len(scored),
        "unique_mixed_sample_count": len(
            {
                sample.id
                for view in views
                for sample in view.samples
                if len(sample.slots) > 1
            }
        ),
        "views": scored,
        "aggregate": aggregate,
    }


def _print_scores(label: str, scores: dict, metric: str) -> None:
    for treatment, palettes in scores.items():
        for palette, group in palettes.items():
            models = "  ".join(
                f"{model}={score:.2f}" for model, score in group[metric].items()
            )
            print(f"{label} | {treatment} | {palette} | {models}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", type=Path, help="JSON with scanner filaments and camera RGB samples"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="Path for the JSON report"
    )
    parser.add_argument(
        "--white-slot", type=int, default=5, help="Physical pure white slot (default 5)"
    )
    parser.add_argument(
        "--black-slot", type=int, default=4, help="Physical black slot (default 4)"
    )
    args = parser.parse_args()
    try:
        contents = args.input.read_bytes()
        report = benchmark(
            json.loads(contents),
            args.white_slot,
            args.black_slot,
        )
        if args.output.exists() and args.output.samefile(args.input):
            raise ValueError("output must be a different file from input")
        report["input_sha256"] = sha256(contents).hexdigest()
        args.output.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))

    print(report["metric"])
    for view in report["views"]:
        _print_scores(view["id"], view["treatments"], "rmse")
    _print_scores("Mean of plates", report["aggregate"], "mean_plate_rmse")


if __name__ == "__main__":
    main()
