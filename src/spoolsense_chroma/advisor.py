"""Bounded, predicted benefit of adding one catalogue filament to a palette."""

from itertools import combinations, pairwise
from math import fsum
from pathlib import Path
from typing import Annotated, Literal

import colour
import numpy as np
from pydantic import Field, model_validator

from .colors import Lab, hex_to_lab
from .limits import MAX_FILAMENTS
from .mixing import YuleNielsenMixingModel
from .planner import FilamentInput, SolveInput, _solve
from .storage import ColorStore
from .sync import catalogue_path

MAX_SCANNED = 5000
MAX_SHORTLIST = 12
MAX_NEW_RECIPES = 60_000
# Leaves room for one complete additional-slot grid at 15 existing filaments,
# 5% steps and 256 targets. Screening alone is bounded by MAX_SCANNED × 256.
MAX_RECIPE_TARGET_COMPARISONS = 3_500_000


class AdvisorInput(SolveInput):
    source: Literal["ofd", "filamentcolors"] = "ofd"
    areas: (
        list[Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]] | None
    ) = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def advisor_limits(self):
        if self.prediction.mode != "color-only":
            raise ValueError("The extra-color advisor currently requires color-only prediction")
        if len(self.filaments) >= MAX_FILAMENTS:
            raise ValueError(
                "Remove a filament before asking which additional color to add"
            )
        if len({f.material.casefold() for f in self.filaments}) != 1:
            raise ValueError(
                "Use one material throughout the palette before requesting recommendations"
            )
        if self.areas is not None and (
            len(self.areas) != len(self.targets) or not any(self.areas)
        ):
            raise ValueError(
                "Supply a nonnegative surface area for each target and at least one positive area"
            )
        return self


def _lab(filament):
    return (
        Lab(*filament.lab)
        if filament.lab_provenance == "measured"
        else hex_to_lab(filament.hex)
    )


def _new_recipes(count, step, max_components):
    units = 100 // step
    for size in range(1, min(max_components, count + 1) + 1):
        for prior in combinations(range(count), size - 1):
            indices = (*prior, count)
            for cuts in combinations(range(1, units), size - 1):
                ratios = [(b - a) / units for a, b in pairwise((0, *cuts, units))]
                if min(ratios) >= 0.1:
                    yield indices, ratios


def _metrics(distances, weights):
    return {
        "weighted_mean_delta_e": fsum(
            float(d) * w for d, w in zip(distances, weights, strict=True)
        ),
        "worst_delta_e": float(max(distances)),
    }


def advise(body: AdvisorInput, db_path: Path, *, public=False):
    path = catalogue_path(db_path, body.source)
    if not path.exists():
        raise ValueError(
            "The selected catalogue is empty. Refresh it before requesting recommendations."
        )
    # A different physical palette cannot inherit a measured profile's validity.
    settings = body.model_dump(include=set(SolveInput.model_fields), mode="json")
    settings.update(calibration=None, print_context=None, prefer_fewer_filaments=False)
    baseline = _solve(SolveInput.model_validate(settings))
    distances = np.asarray([recipe["delta_e"] for recipe in baseline["recipes"]])
    raw_weights = body.areas if body.areas is not None else [1.0] * len(body.targets)
    largest = max(raw_weights)
    scaled = [weight / largest for weight in raw_weights]
    total_weight = fsum(scaled)
    weights = [weight / total_weight for weight in scaled]
    warnings = [
        "Recommendations are predicted improvements, not measured print results.",
        "A bounded shortlist is ranked by single-color potential, then tested with mixed recipes. It is not a search of every catalogue combination.",
        "Check material compatibility and physical printer capacity before adding a spool.",
    ]
    if body.calibration is not None:
        warnings.append(
            "This comparison uses the general layer model for both palettes. Your printed calibration does not apply to a new physical palette."
        )
    if body.prefer_fewer_filaments:
        warnings.append(
            "Both palettes use their closest color matches for this comparison. The fewer-filaments preference applies when you solve the palette."
        )
    # Exact baseline matches cannot improve. Zero-area targets still contribute
    # to the reported worst distance but cannot influence shortlist screening.
    updatable = [
        i
        for i, target in enumerate(body.targets)
        if target not in body.overrides and distances[i] > 0
    ]
    ranked_targets = [i for i in updatable if weights[i] > 0]
    targets = [hex_to_lab(target) for target in body.targets]
    current_labs = [_lab(f) for f in body.filaments]
    seen = {tuple(lab) for lab in current_labs}
    candidates = []
    scanned = total = 0
    material = body.filaments[0].material.casefold()
    with ColorStore(path) as store:
        if not ranked_targets:
            # Report the same catalogue count without scoring rows.
            _, total = store.search(
                filament_type=body.filaments[0].material,
                include_manual=not public,
                limit=1,
            )
        while ranked_targets and scanned < MAX_SCANNED:
            entries, total = store.search(
                filament_type=body.filaments[0].material,
                include_manual=not public,
                limit=min(100, MAX_SCANNED - scanned),
                offset=scanned,
            )
            if not entries:
                break
            for entry in entries:
                color = entry.color
                family = entry.parent_type or color.filament_type
                if family.casefold() != material:
                    continue
                try:
                    filament = FilamentInput(
                        name=color.name,
                        manufacturer=color.manufacturer,
                        material=family,
                        hex=color.hex_color,
                        lab=color.lab,
                        td_mm=entry.transmission_distance,
                    )
                except ValueError:
                    continue
                lab = _lab(filament)
                signature = tuple(lab)
                if signature in seen:
                    continue
                seen.add(signature)
                candidates.append((entry.id, filament, lab, entry.origin))
            scanned += len(entries)
            if scanned >= total:
                break
    metrics = _metrics(distances, weights)
    result = {
        "baseline": metrics,
        "source": body.source,
        "scanned": scanned,
        "catalogue_matches": total,
        "eligible": len(candidates),
        "evaluated": 0,
        "new_recipes_evaluated": 0,
        "recipe_target_comparisons": 0,
        "shortlist_limit": MAX_SHORTLIST,
        "weighting": "surface_area" if body.areas is not None else "equal_targets",
        "results": [],
        "warnings": warnings,
        "mix_model": baseline["mix_model"],
    }
    if not ranked_targets:
        warnings.append(
            "Every positive-weight target is pinned or already matches exactly."
        )
        return result
    if scanned < total:
        warnings.append(
            f"Only the first {scanned} matching catalogue entries were scanned."
        )
    if not candidates:
        return result
    candidate_labs = np.asarray([entry[2] for entry in candidates])
    scores = np.zeros(len(candidates))
    tie_distance = np.full(len(candidates), np.inf)
    for index in ranked_targets:
        candidate_distances = colour.difference.delta_E_CIE2000(
            targets[index], candidate_labs
        )
        if not np.isfinite(candidate_distances).all():
            raise ValueError(
                "Catalogue colors exceed the numerical range for comparison"
            )
        tie_distance = np.minimum(tie_distance, candidate_distances)
        scores += weights[index] * np.maximum(0, distances[index] - candidate_distances)
    recipes = list(
        _new_recipes(len(current_labs), body.step_percent, body.max_components)
    )
    comparisons_per_candidate = len(recipes) * len(updatable)
    limit = min(
        MAX_SHORTLIST,
        MAX_NEW_RECIPES // len(recipes),
        MAX_RECIPE_TARGET_COMPARISONS // comparisons_per_candidate,
    )
    result["shortlist_limit"] = limit
    shortlist = sorted(
        range(len(candidates)),
        key=lambda i: (-scores[i], tie_distance[i], candidates[i][0]),
    )[:limit]
    model = YuleNielsenMixingModel()
    for candidate_index in shortlist:
        identifier, filament, lab, origin = candidates[candidate_index]
        labs = [*current_labs, lab]
        predictions = np.asarray(
            [
                model.predict([labs[i] for i in indices], ratios)
                for indices, ratios in recipes
            ]
        )
        after = distances.copy()
        for index in updatable:
            candidate_distances = colour.difference.delta_E_CIE2000(
                targets[index], predictions
            )
            if not np.isfinite(candidate_distances).all():
                raise ValueError(
                    "Recipe colors exceed the numerical range for comparison"
                )
            after[index] = min(after[index], float(np.min(candidate_distances)))
        updated = _metrics(after, weights)
        improvement = (
            metrics["weighted_mean_delta_e"] - updated["weighted_mean_delta_e"]
        )
        if improvement > 1e-8:
            result["results"].append(
                {
                    "id": identifier,
                    "origin": origin,
                    "filament": filament.model_dump(mode="json"),
                    "after": updated,
                    "weighted_improvement": improvement,
                    "worst_improvement": metrics["worst_delta_e"]
                    - updated["worst_delta_e"],
                    "target_delta_e": [float(value) for value in after],
                }
            )
    result["results"].sort(
        key=lambda row: (
            -row["weighted_improvement"],
            row["after"]["worst_delta_e"],
            row["id"],
        )
    )
    result["evaluated"] = len(shortlist)
    result["new_recipes_evaluated"] = len(shortlist) * len(recipes)
    result["recipe_target_comparisons"] = len(shortlist) * comparisons_per_candidate
    return result
