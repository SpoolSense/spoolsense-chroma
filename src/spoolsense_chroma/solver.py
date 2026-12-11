"""Grid search over physical filament recipes using predicted CIEDE2000."""

from collections.abc import Callable, Sequence
from itertools import combinations, pairwise
from math import isfinite

import colour
import numpy as np

from .colors import Lab, delta_e_2000, lab_to_hex, validate_lab
from .limits import MAX_FILAMENTS
from .mixing import IndexedMixingModel, MixingModel, NaiveLabMixingModel

type RecipeLookup = Callable[[Sequence[int], Sequence[float]], Lab | None]


def _recipe_result(
    indices: Sequence[int],
    ratios: list[float],
    prediction: Lab,
    distance: float,
    calibrated: bool | None,
) -> dict:
    result = {
        "indices": list(indices),
        "ratios": list(ratios),
        "predicted_lab": list(prediction),
        "predicted_hex": lab_to_hex(prediction),
        "delta_e": distance,
        "out_of_gamut": distance > 15,
    }
    if calibrated is not None:
        result["calibrated"] = calibrated
    return result


def _predict(
    model: MixingModel | IndexedMixingModel,
    selected: list[Lab],
    indices: Sequence[int],
    ratios: list[float],
    measured_lookup: RecipeLookup | None,
) -> tuple[Lab, bool | None]:
    if measured_lookup is not None:
        measured = measured_lookup(indices, ratios)
        if measured is not None:
            return measured, True
    # Models with per-spool properties must use slot identity, not Lab equality.
    indexed_predict = getattr(model, "predict_recipe", None)
    prediction = (indexed_predict(selected, indices, ratios) if indexed_predict is not None
                  else model.predict(selected, ratios))
    return prediction, None if measured_lookup is None else False


def evaluate_recipe(
    target: Lab,
    filaments: list[Lab],
    indices: list[int],
    ratios: list[float],
    *,
    model: MixingModel | IndexedMixingModel,
    measured_lookup: RecipeLookup | None = None,
) -> dict:
    """Report a recipe with prevalidated slot indices and shares."""
    prediction, calibrated = _predict(
        model, [filaments[index] for index in indices], indices, ratios, measured_lookup
    )
    distance = delta_e_2000(target, prediction)
    if not isfinite(distance):
        raise ValueError("Lab coordinates exceed the numerical range for CIEDE2000")
    return _recipe_result(indices, ratios, prediction, distance, calibrated)


def solve_recipes(
    targets: list[Lab],
    filaments: list[Lab],
    *,
    step_percent: int = 10,
    max_components: int = 3,
    model: MixingModel | IndexedMixingModel | None = None,
    measured_lookup: RecipeLookup | None = None,
    additional_recipes: Sequence[dict] = (),
) -> list[dict]:
    """Return one best recipe per target, with zero-based slots and fractional ratios.

    Each mixed component has at least 10%, matching the supported slicer editors.
    Grid steps are search resolution, not physical layer-height resolution.
    The default Lab average has no print calibration. A best ΔE2000 above 15
    flags a poor predicted match for this palette, model and grid.
    A measured lookup replaces predictions for exact matches. Additional
    recipes are prevalidated measurements outside the automatic search grid.
    """
    recipes, _ = solve_recipe_plan(
        targets,
        filaments,
        step_percent=step_percent,
        max_components=max_components,
        model=model,
        measured_lookup=measured_lookup,
        additional_recipes=additional_recipes,
    )
    return recipes


def _smallest_slot_set(
    coverage: list[int],
    slot_count: int,
    pinned_slots: frozenset[int],
    target_count: int,
) -> int:
    # Each entry starts with targets covered by recipes using exactly that mask.
    # Propagate coverage from subsets to supersets, one slot bit at a time.
    for slot in range(slot_count):
        bit = 1 << slot
        for mask in range(bit, len(coverage)):
            if mask & bit:
                coverage[mask] |= coverage[mask ^ bit]

    covered_targets = (1 << target_count) - 1
    pinned = sum(1 << slot for slot in pinned_slots)
    optional_bits = [
        1 << slot for slot in range(slot_count) if slot not in pinned_slots
    ]
    # combinations visits equally sized sets in physical slot order.
    for size in range(len(optional_bits) + 1):
        for bits in combinations(optional_bits, size):
            mask = pinned | sum(bits)
            if coverage[mask] == covered_targets:
                return mask
    raise RuntimeError("The full filament palette must cover every target")


def solve_recipe_plan(
    targets: list[Lab],
    filaments: list[Lab],
    *,
    step_percent: int = 10,
    max_components: int = 3,
    model: MixingModel | IndexedMixingModel | None = None,
    measured_lookup: RecipeLookup | None = None,
    additional_recipes: Sequence[dict] = (),
    prefer_fewer_filaments: bool = False,
    max_extra_delta_e: float = 2.0,
    pinned_slots: frozenset[int] = frozenset(),
) -> tuple[list[dict], set[int]]:
    """Return automatic recipes and physical slots used by independent best matches.

    Pinned slots count toward both plans, even when only manual recipes use them.
    """
    if not 1 <= len(filaments) <= MAX_FILAMENTS:
        raise ValueError(f"supply between 1 and {MAX_FILAMENTS} physical filaments")
    if type(step_percent) is not int or step_percent not in (5, 10, 20, 25, 50):
        raise ValueError("step_percent must be one of 5, 10, 20, 25 or 50")
    if type(max_components) is not int or not 1 <= max_components <= 3:
        raise ValueError("max_components must be between 1 and 3")
    if type(prefer_fewer_filaments) is not bool:
        raise ValueError("prefer_fewer_filaments must be true or false")
    if type(max_extra_delta_e) not in (float, int) or not 0 <= max_extra_delta_e <= 5:
        raise ValueError("max_extra_delta_e must be between 0 and 5")
    if any(
        type(slot) is not int or not 0 <= slot < len(filaments) for slot in pinned_slots
    ):
        raise ValueError("Pinned slots must belong to the physical palette")
    for filament in filaments:
        validate_lab(filament)
    for target in targets:
        validate_lab(target)
    baseline_slots = set(pinned_slots)
    if not targets:
        return [], baseline_slots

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
                prediction, calibrated = _predict(
                    model, selected, indices, ratios, measured_lookup
                )
                validate_lab(prediction)
                recipes.append((indices, ratios, calibrated))
                predictions.append(prediction)

    if measured_lookup is not None:
        for recipe in additional_recipes:
            indices, ratios = recipe["indices"], recipe["ratios"]
            if len(indices) > max_components or all(
                round(ratio * 100) % step_percent == 0 for ratio in ratios
            ):
                continue
            prediction = measured_lookup(indices, ratios)
            if prediction is not None:
                validate_lab(prediction)
                recipes.append((indices, ratios, True))
                predictions.append(prediction)

    predicted_labs = np.asarray(predictions)
    best_matches = []
    slot_matches = []
    if prefer_fewer_filaments:
        slot_masks, mask_groups = np.unique(
            [sum(1 << slot for slot in indices) for indices, _, _ in recipes],
            return_inverse=True,
        )
        coverage = [0] * (1 << len(filaments))

    for target_index, target in enumerate(targets):
        distances = colour.difference.delta_E_CIE2000(target, predicted_labs)
        if not np.isfinite(distances).all():
            raise ValueError("Lab coordinates exceed the numerical range for CIEDE2000")
        best = int(np.argmin(distances))
        best_matches.append((float(distances[best]), best))
        baseline_slots.update(recipes[best][0])
        if prefer_fewer_filaments:
            # Retain only the best candidate per exact slot set. This keeps
            # storage bounded by the number of slot sets, not ratio variants.
            minima = np.full(len(slot_masks), np.inf)
            np.minimum.at(minima, mask_groups, distances)
            tied = np.flatnonzero(distances == minima[mask_groups])
            candidates = np.full(len(slot_masks), len(recipes), dtype=np.intp)
            np.minimum.at(candidates, mask_groups[tied], tied)
            slot_matches.append((minima, candidates))

            limit = distances[best] + max_extra_delta_e
            for mask in slot_masks[minima <= limit]:
                coverage[mask] |= 1 << target_index

    if prefer_fewer_filaments:
        mask = _smallest_slot_set(coverage, len(filaments), pinned_slots, len(targets))
        allowed = (slot_masks & mask) == slot_masks
        best_matches = [
            min(zip(minima[allowed], candidates[allowed], strict=True))
            for minima, candidates in slot_matches
        ]

    results = []
    for distance, best in best_matches:
        indices, ratios, calibrated = recipes[best]
        results.append(
            _recipe_result(
                indices, ratios, predictions[best], float(distance), calibrated
            )
        )
    return results, baseline_slots
