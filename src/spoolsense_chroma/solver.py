"""Grid search over physical filament recipes using predicted CIEDE2000."""

from collections.abc import Sequence
from itertools import combinations, pairwise
from math import isfinite

import colour
import numpy as np

from .colors import Lab, delta_e_2000, lab_to_hex, validate_lab
from .limits import MAX_FILAMENTS
from .mixing import MixingModel, NaiveLabMixingModel


def _recipe_result(
    indices: Sequence[int], ratios: list[float], prediction: Lab, distance: float
) -> dict:
    return {
        "indices": list(indices),
        "ratios": list(ratios),
        "predicted_lab": list(prediction),
        "predicted_hex": lab_to_hex(prediction),
        "delta_e": distance,
        "out_of_gamut": distance > 15,
    }


def evaluate_recipe(
    target: Lab,
    filaments: list[Lab],
    indices: list[int],
    ratios: list[float],
    *,
    model: MixingModel,
) -> dict:
    """Report a recipe with prevalidated slot indices and shares."""
    prediction = model.predict([filaments[index] for index in indices], ratios)
    distance = delta_e_2000(target, prediction)
    if not isfinite(distance):
        raise ValueError("Lab coordinates exceed the numerical range for CIEDE2000")
    return _recipe_result(indices, ratios, prediction, distance)


def solve_recipes(
    targets: list[Lab],
    filaments: list[Lab],
    *,
    step_percent: int = 10,
    max_components: int = 3,
    model: MixingModel | None = None,
) -> list[dict]:
    """Return one best recipe per target, with zero-based slots and fractional ratios.

    Each mixed component has at least 10%, matching the supported slicer editors.
    Grid steps are search resolution, not physical layer-height resolution.
    The default Lab average has no print calibration. A best ΔE2000 above 15
    flags a poor predicted match for this palette, model and grid.
    """
    if not 1 <= len(filaments) <= MAX_FILAMENTS:
        raise ValueError(f"supply between 1 and {MAX_FILAMENTS} physical filaments")
    if type(step_percent) is not int or step_percent not in (5, 10, 20, 25, 50):
        raise ValueError("step_percent must be one of 5, 10, 20, 25 or 50")
    if type(max_components) is not int or not 1 <= max_components <= 3:
        raise ValueError("max_components must be between 1 and 3")
    for filament in filaments:
        validate_lab(filament)
    for target in targets:
        validate_lab(target)
    if not targets:
        return []

    if model is None:
        model = NaiveLabMixingModel()
    units = 100 // step_percent
    recipes = []
    predictions = []
    # Short recipes and lower slot indices come first to break equal-distance ties.
    for size in range(1, min(max_components, len(filaments), units) + 1):
        for indices in combinations(range(len(filaments)), size):
            selected = [filaments[i] for i in indices]
            # Splitting the grid at internal boundaries gives positive shares
            # that total 100%, with each possible allocation visited once.
            for cuts in combinations(range(1, units), size - 1):
                ratios = [
                    (end - start) / units for start, end in pairwise((0, *cuts, units))
                ]
                if any(ratio < 0.1 for ratio in ratios):
                    continue
                prediction = model.predict(selected, ratios)
                validate_lab(prediction)
                recipes.append((indices, ratios))
                predictions.append(prediction)

    predicted_labs = np.asarray(predictions)
    results = []
    for target in targets:
        distances = colour.difference.delta_E_CIE2000(target, predicted_labs)
        if not np.isfinite(distances).all():
            raise ValueError("Lab coordinates exceed the numerical range for CIEDE2000")
        best = int(np.argmin(distances))
        indices, ratios = recipes[best]
        results.append(
            _recipe_result(indices, ratios, predictions[best], float(distances[best]))
        )
    return results
