"""Retrospective scanner-only mixing benchmark on sidewall photo observations.

The shared HSV transform preserves hue and limits saturation and value gain
to threefold as a fixed guard when extrapolating to near-neutral or dark inputs.
"""

import argparse
import json
import math
from collections import defaultdict
from colorsys import hsv_to_rgb, rgb_to_hsv
from fractions import Fraction
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import NamedTuple

import numpy as np
from colour.models import eotf_inverse_sRGB, eotf_sRGB

if __package__:
    from .benchmark_sidewalls import _object, _read_views, _white_normalize
else:
    from benchmark_sidewalls import _object, _read_views, _white_normalize

from spoolsense_chroma.colors import SRGB, lab_to_srgb, srgb_to_lab
from spoolsense_chroma.td_mixing import PredictionSettings, TDSidewallMixingModel

PATH_MM = 0.2
HSV_GAIN_LIMIT = 3.0
SATURATION_EXPONENTS = (0.25, 0.5, 1.0)
VALUE_EXPONENTS = (0.5, 0.75, 1.0)
MIXING_EXPONENTS = (3, 6)
TD_FRACTIONS = (0.0, 0.5, 1.0)


class Parameters(NamedTuple):
    saturation_exponent: float
    value_exponent: float
    mixing_exponent: int
    td_fraction: float


BASELINES = {
    "identity_n3": Parameters(1.0, 1.0, 3, 0.0),
    "identity_n6": Parameters(1.0, 1.0, 6, 0.0),
    "identity_td_experimental": Parameters(1.0, 1.0, 3, 0.5),
}
# Baselines come first so that exact training ties prefer an identity transform.
GRID = tuple(
    dict.fromkeys(
        (
            *BASELINES.values(),
            *map(
                Parameters._make,
                product(
                    SATURATION_EXPONENTS,
                    VALUE_EXPONENTS,
                    MIXING_EXPONENTS,
                    TD_FRACTIONS,
                ),
            ),
        )
    )
)
COLOR_ONLY_INDICES = [
    i for i, parameters in enumerate(GRID) if parameters.td_fraction == 0
]
BASELINE_INDICES = tuple(GRID.index(parameters) for parameters in BASELINES.values())
SCORE_NAMES = ("selected", "best_color_only", "selected_td_disabled", *BASELINES)
AXES = (SATURATION_EXPONENTS, VALUE_EXPONENTS, MIXING_EXPONENTS, TD_FRACTIONS)


class Recipe(NamedTuple):
    slots: tuple[int, ...]
    weights: tuple[Fraction, ...]


class Fold(NamedTuple):
    mixtures: list[Recipe]
    pure: list[Recipe]
    held_slot: int | None = None


def predict_rgb(
    colors: tuple[SRGB, ...],
    td_mm: tuple[float | None, ...],
    weights: tuple[float, ...],
    parameters: Parameters,
) -> SRGB:
    """Predict encoded RGB from active scanner colors, TD, and recipe weights."""
    saturation, value, exponent, fraction = parameters
    transformed = colors
    if (saturation, value) != (1.0, 1.0):
        transformed = tuple(
            hsv_to_rgb(
                h,
                min(s**saturation, HSV_GAIN_LIMIT * s),
                min(v**value, HSV_GAIN_LIMIT * v),
            )
            for h, s, v in (rgb_to_hsv(*color) for color in colors)
        )
    settings = PredictionSettings(
        mode="td-experimental", effective_path_mm=PATH_MM, cross_band_fraction=fraction
    )
    model = TDSidewallMixingModel(list(td_mm), settings)
    if exponent == 3:
        selected = [srgb_to_lab(color) for color in transformed]
        return lab_to_srgb(model.predict_recipe(selected, range(len(colors)), weights))

    transmission = model.transmission
    if fraction and all(t is not None for t in transmission):
        average = math.sumprod(weights, transmission)
        weights = tuple(
            w * (1 + fraction * (average - t))
            for w, t in zip(weights, transmission, strict=True)
        )
    roots = eotf_sRGB(transformed) ** (1 / exponent)
    linear = (np.asarray(weights) @ roots) ** exponent
    red, green, blue = eotf_inverse_sRGB(np.clip(linear, 0, 1))
    return float(red), float(green), float(blue)


def _predict_grid(scanner: list[SRGB], td_mm: list[float | None], recipe: Recipe):
    colors = tuple(scanner[slot - 1] for slot in recipe.slots)
    td = tuple(td_mm[slot - 1] for slot in recipe.slots)
    weights = tuple(map(float, recipe.weights))
    return np.asarray(
        [predict_rgb(colors, td, weights, parameters) for parameters in GRID]
    )


def _recipe(slots: tuple[int, ...], row: dict) -> Recipe:
    amounts = dict(zip(row["physical_slots"], row["ratios"], strict=True))
    weights = tuple(Fraction(str(amounts[slot])) for slot in slots)
    total = sum(weights)
    return Recipe(slots, tuple(weight / total for weight in weights))


def _score_views(views, rows, white_slot: int):
    by_plate = {"raw": defaultdict(list), "white_normalized": defaultdict(list)}
    predictions = {}
    recipes_by_id = {}
    clipped_channels = {}
    for view, row in zip(views, rows, strict=True):
        camera = np.asarray([sample.camera for sample in view.samples])
        white = next(
            sample.camera for sample in view.samples if sample.slots == (white_slot,)
        )
        try:
            normalized, clipped = _white_normalize(camera, white)
        except ValueError as error:
            raise ValueError(f"{view.id} slot {white_slot} {error}") from error
        clipped_channels[view.id] = clipped

        keys = []
        for sample, sample_row in zip(view.samples, row["samples"], strict=True):
            recipe = _recipe(sample.slots, sample_row)
            if recipes_by_id.setdefault(sample.id, recipe) != recipe:
                raise ValueError(
                    f"{sample.id} has inconsistent exact ratios across views"
                )
            keys.append(recipe)
            if recipe not in predictions:
                predictions[recipe] = _predict_grid(view.scanner, view.td_mm, recipe)

        for treatment, targets in (("raw", camera), ("white_normalized", normalized)):
            by_view = defaultdict(list)
            for recipe, target in zip(keys, targets, strict=True):
                squared = np.mean(((predictions[recipe] - target) * 255) ** 2, axis=1)
                by_view[recipe].append(squared)
            for recipe, repeated in by_view.items():
                by_plate[treatment][view.plate, recipe].append(
                    np.mean(repeated, axis=0)
                )

    losses = {}
    for treatment, plates in by_plate.items():
        by_recipe = defaultdict(list)
        for (_, recipe), repeated in plates.items():
            by_recipe[recipe].append(np.mean(repeated, axis=0))
        losses[treatment] = {
            recipe: np.mean(repeated, axis=0) for recipe, repeated in by_recipe.items()
        }
    return losses, recipes_by_id, clipped_channels


def _report_scores(errors: dict[Recipe, np.ndarray]) -> dict:
    rmse = np.sqrt(np.mean(list(errors.values()), axis=0))
    return {
        "recipe_count": len(errors),
        "rmse": dict(zip(SCORE_NAMES, map(float, rmse), strict=True)),
    }


def _evaluate(losses: dict[Recipe, np.ndarray], folds: list[Fold]) -> dict:
    mixtures = {recipe for recipe in losses if len(recipe.slots) > 1}
    held_errors = defaultdict(list)
    pure_errors = {}
    reports = []
    for fold in folds:
        train = sorted(mixtures.difference(fold.mixtures))
        if not train or not fold.mixtures:
            raise ValueError(
                f"fold {fold.held_slot or len(reports) + 1} needs train and test mixtures"
            )
        training_loss = np.mean([losses[recipe] for recipe in train], axis=0)
        selected = int(np.argmin(training_loss))
        parameters = GRID[selected]
        best_color_only = min(COLOR_ONLY_INDICES, key=training_loss.__getitem__)
        td_disabled = GRID.index(parameters._replace(td_fraction=0.0))
        indices = [selected, best_color_only, td_disabled, *BASELINE_INDICES]
        test = {recipe: losses[recipe][indices] for recipe in fold.mixtures}
        endpoints = {recipe: losses[recipe][indices] for recipe in fold.pure}
        for recipe, errors in test.items():
            held_errors[recipe].append(errors)
        pure_errors.update(endpoints)

        report = {
            "parameters": parameters._asdict(),
            "selected_at_grid_boundary": [
                name
                for (name, value), axis in zip(
                    parameters._asdict().items(), AXES, strict=True
                )
                if value in (axis[0], axis[-1])
            ],
            "best_color_only_parameters": GRID[best_color_only]._asdict(),
            "training_mixture_recipe_count": len(train),
            "training_mixture_rmse": float(np.sqrt(training_loss[selected])),
            "training_mixture_rmse_best_color_only": float(
                np.sqrt(training_loss[best_color_only])
            ),
            "test_mixtures": _report_scores(test),
        }
        if fold.held_slot is None:
            report["held_recipes"] = [
                {
                    "physical_slots": recipe.slots,
                    "ratios": tuple(map(str, recipe.weights)),
                }
                for recipe in fold.mixtures
            ]
        else:
            report["held_slot"] = fold.held_slot
            report["held_pure_endpoint"] = _report_scores(endpoints)
        reports.append(report)

    return {
        "folds": reports,
        "test_mixtures": _report_scores(
            {recipe: np.mean(errors, axis=0) for recipe, errors in held_errors.items()}
        ),
        "test_mixture_fold_appearances": sum(map(len, held_errors.values())),
        "held_pure_endpoints": _report_scores(pure_errors) if pure_errors else None,
    }


def benchmark(data: object, white_slot: int = 5, black_slot: int = 4) -> dict:
    dataset = _object(data, "dataset")
    views = _read_views(dataset, white_slot, black_slot)
    palette = (views[0].scanner, views[0].td_mm)
    if any((view.scanner, view.td_mm) != palette for view in views):
        raise ValueError(
            "all plates must use the same scanner palette by physical slot"
        )
    losses, recipes_by_id, clipped_channels = _score_views(
        views, dataset["views"], white_slot
    )
    mixtures = sorted(
        {recipe for recipe in recipes_by_id.values() if len(recipe.slots) > 1}
    )
    pure = sorted(set(recipes_by_id.values()).difference(mixtures))
    group_count = min(5, len(mixtures))
    if group_count < 2:
        raise ValueError(
            "grouped recipe validation needs at least two distinct mixtures"
        )
    recipe_folds = [
        Fold(mixtures[index::group_count], []) for index in range(group_count)
    ]
    slot_folds = [
        Fold([recipe for recipe in mixtures if slot in recipe.slots], [endpoint], slot)
        for endpoint in pure
        for (slot,) in (endpoint.slots,)
    ]
    normalized_slot_folds = [
        fold for fold in slot_folds if fold.held_slot != white_slot
    ]
    return {
        "schema_version": 1,
        "statistic": dataset.get("statistic"),
        "metric": "RMSE of encoded camera RGB channels on a 0–255 scale",
        "aggregation": "Average squared channel errors within recipe and view, then across views within plate, plates within recipe, and test appearances within recipe. Each recipe has equal weight in RMSE.",
        "selection": "Minimum training mixture RMSE in a fixed grid. Exact ties follow grid order with the identity baselines first. Pure endpoints are scored in slot folds only.",
        "candidate": "The common scanner HSV transform preserves hue and caps each powered saturation and value at the original component times hsv_gain_limit. This fixed extrapolation guard was chosen to bound gains near zero. best_color_only repeats training with the TD fraction fixed at zero. selected_td_disabled keeps the selected HSV and mixing exponents with the TD fraction set to zero.",
        "scope": {
            "retrospective": True,
            "independent_validation": False,
            "colorimetric_ground_truth": False,
            "physical_palette_count": 1,
            "physical_slot_count": len(palette[0]),
            "measurement": "Sidewall photo RGB from one shared scanner palette across the supplied plates. Generalization to different spools, printers, or lighting remains untested.",
            "white_normalization": "The white control scales photo outcomes only. The normalized slot protocol omits the held-white fold. The raw slot protocol scores every slot without white normalization.",
        },
        "input_counts": {
            "mixed_tile_ids": sum(
                len(recipe.slots) > 1 for recipe in recipes_by_id.values()
            ),
            "mixed_recipes": len(mixtures),
            "pure_tile_ids": sum(
                len(recipe.slots) == 1 for recipe in recipes_by_id.values()
            ),
            "views": len(views),
            "plates": len({view.plate for view in views}),
        },
        "white_slot": white_slot,
        "views": [
            {
                "id": view.id,
                "plate": view.plate,
                "source_sha256": view.source_sha256,
                "sample_count": len(view.samples),
                "white_normalization_clipped_channels": clipped_channels[view.id],
            }
            for view in views
        ],
        "effective_path_mm": PATH_MM,
        "hsv_gain_limit": HSV_GAIN_LIMIT,
        "grid": [parameters._asdict() for parameters in GRID],
        "baselines": {name: params._asdict() for name, params in BASELINES.items()},
        "leave_one_slot_out": {
            "raw": _evaluate(losses["raw"], slot_folds),
            "white_normalized": _evaluate(
                losses["white_normalized"], normalized_slot_folds
            ),
        },
        "grouped_recipe": _evaluate(losses["white_normalized"], recipe_folds),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", type=Path, help="Development sidewall camera-means JSON"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Path for the JSON report"
    )
    parser.add_argument("--white-slot", type=int, default=5)
    parser.add_argument("--black-slot", type=int, default=4)
    args = parser.parse_args()
    try:
        contents = args.input.read_bytes()
        if args.output.exists() and args.output.samefile(args.input):
            raise ValueError("output must be a different file from input")
        report = benchmark(json.loads(contents), args.white_slot, args.black_slot)
        report["input_sha256"] = sha256(contents).hexdigest()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
