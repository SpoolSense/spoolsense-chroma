from itertools import combinations

import pytest
from pydantic import ValidationError

from spoolsense_chroma.colors import Lab, hex_to_lab
from spoolsense_chroma.planner import SolveInput, _solve
from spoolsense_chroma.solver import solve_recipe_plan, solve_recipes


def brute_force_plan(targets, palette, pinned, penalty, max_components):
    options = {"step_percent": 25, "max_components": max_components}
    baseline = solve_recipes(targets, palette, **options)
    for size in range(max(1, len(pinned)), len(palette) + 1):
        for slots in combinations(range(len(palette)), size):
            if not pinned.issubset(slots):
                continue
            results = solve_recipes(targets, [palette[i] for i in slots], **options)
            if all(
                recipe["delta_e"] <= best["delta_e"] + penalty
                for recipe, best in zip(results, baseline, strict=True)
            ):
                recipes = [
                    {**recipe, "indices": [slots[i] for i in recipe["indices"]]}
                    for recipe in results
                ]
                baseline_slots = pinned.union(
                    i for recipe in baseline for i in recipe["indices"]
                )
                return recipes, baseline_slots
    raise AssertionError("No plan matched the full palette")


@pytest.mark.parametrize(
    ("pinned", "penalty", "max_components"),
    [
        (frozenset(), 0, 2),
        (frozenset(), 3, 1),
        (frozenset({4}), 5, 2),
        (frozenset({1, 3}), 2, 3),
    ],
)
def test_slot_optimum_matches_exhaustive_subset_search(pinned, penalty, max_components):
    palette = [
        Lab(46, 0, 0),
        Lab(49, 0, 0),
        Lab(52, 0, 0),
        Lab(50, 40, 40),
        Lab(50, -40, 20),
    ]
    targets = [palette[0], palette[2], Lab(50, 20, 20), Lab(50, 90, -20)]
    expected, baseline_slots = brute_force_plan(
        targets, palette, pinned, penalty, max_components
    )
    recipes, baseline = solve_recipe_plan(
        targets,
        palette,
        step_percent=25,
        max_components=max_components,
        prefer_fewer_filaments=True,
        pinned_slots=pinned,
        max_extra_delta_e=penalty,
    )
    assert baseline == baseline_slots
    assert [recipe["indices"] for recipe in recipes] == [r["indices"] for r in expected]
    assert [recipe["ratios"] for recipe in recipes] == [r["ratios"] for r in expected]
    assert [r["delta_e"] for r in recipes] == pytest.approx(
        [r["delta_e"] for r in expected]
    )


def test_portfolio_evaluates_all_256_targets_and_preserves_lexicographic_ties():
    dark, white = Lab(0, 0, 0), Lab(100, 0, 0)
    targets = [dark] * 255 + [white]
    recipes, baseline = solve_recipe_plan(
        targets,
        [dark, white, dark, white],
        max_components=1,
        prefer_fewer_filaments=True,
        max_extra_delta_e=0,
    )
    assert baseline == {0, 1}
    assert [r["indices"] for r in recipes] == [[0]] * 255 + [[1]]


def test_manual_slots_remain_pinned_with_each_automatic_target_in_tolerance():
    settings = {
        "targets": ["#000000", "#FFFFFF", "#FF0000", "#FF00FF"],
        "filaments": [
            {"name": "Black", "hex": "#000000"},
            {"name": "Near black", "hex": "#111111"},
            {"name": "White", "hex": "#FFFFFF"},
        ],
        "max_components": 1,
        "overrides": {"#FF0000": {"indices": [1], "ratios": [1]}},
        "max_extra_delta_e": 5,
    }
    baseline = _solve(SolveInput.model_validate(settings))
    result = _solve(
        SolveInput.model_validate(settings | {"prefer_fewer_filaments": True})
    )
    assert baseline["filament_usage"] == {
        "used_slots": [1, 2, 3],
        "count": 3,
        "baseline_count": 3,
        "max_extra_delta_e": 5,
        "preference_enabled": False,
    }
    assert result["filament_usage"] == {
        **baseline["filament_usage"],
        "used_slots": [2, 3],
        "count": 2,
        "preference_enabled": True,
    }
    assert any(
        "purge amounts require a sliced project" in w for w in result["warnings"]
    )
    assert result["recipes"][2] == baseline["recipes"][2]
    assert result["recipes"][2]["overridden"]
    assert (
        result["recipes"][3]["out_of_gamut"] and baseline["recipes"][3]["out_of_gamut"]
    )
    for new, old in zip(result["recipes"], baseline["recipes"], strict=True):
        assert new["delta_e"] <= old["delta_e"] + 5

    strict = _solve(
        SolveInput.model_validate(
            settings
            | {
                "prefer_fewer_filaments": True,
                "max_extra_delta_e": 0,
            }
        )
    )
    assert strict["filament_usage"]["used_slots"] == [1, 2, 3]
    assert strict["recipes"] == baseline["recipes"]


def test_all_manual_plan_still_reports_usage_without_auto_targets():
    result = _solve(
        SolveInput.model_validate(
            {
                "targets": ["#999999"],
                "filaments": [
                    {"name": "Black", "hex": "#000000"},
                    {"name": "White", "hex": "#FFFFFF"},
                ],
                "prefer_fewer_filaments": True,
                "overrides": {"#999999": {"indices": [1, 0], "ratios": [0.7, 0.3]}},
            }
        )
    )
    assert result["filament_usage"] == {
        "used_slots": [1, 2],
        "count": 2,
        "baseline_count": 2,
        "max_extra_delta_e": 2.0,
        "preference_enabled": True,
    }
    (recipe,) = result["recipes"]
    assert recipe["indices"] == [1, 0] and recipe["ratios"] == [0.7, 0.3]


def test_preference_can_keep_calibrated_off_grid_recipes_in_the_shared_slot_set():
    blue, near_blue = "#1166CC", "#1568CC"
    filaments = [
        {"name": "Example black", "hex": "#000000"},
        {"name": "Example white", "hex": "#FFFFFF"},
        {"name": "Example gray", "hex": "#888888"},
    ]
    context = {
        "printer": "Example printer",
        "process": "Example process",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.2,
        "slicer": "orca",
        "spool_ids": ["local:example-a", "local:example-b", "local:example-c"],
    }
    settings = {
        "targets": [blue, near_blue, "#FFFFFF"],
        "filaments": filaments,
        "step_percent": 50,
        "overrides": {"#FFFFFF": {"indices": [1], "ratios": [1]}},
        "print_context": context,
        "calibration": {
            "schema_version": 1,
            "name": "Example measurements",
            "instrument": "Example colorimeter",
            "illuminant": "D65",
            "observer": "2",
            "context": context,
            "filaments": filaments,
            "samples": [
                {
                    "indices": indices,
                    "ratios": ratios,
                    "lab": hex_to_lab(target),
                    "print_run": "example",
                    "role": "lookup",
                }
                for target, indices, ratios in (
                    (blue, [0, 1], [0.37, 0.63]),
                    (near_blue, [2], [1]),
                )
            ],
        },
    }
    baseline = _solve(SolveInput.model_validate(settings))
    optimized = _solve(
        SolveInput.model_validate(settings | {"prefer_fewer_filaments": True})
    )
    assert baseline["filament_usage"]["count"] == 3
    assert optimized["filament_usage"]["used_slots"] == [1, 2]
    blue_recipe, near_blue_recipe, manual = optimized["recipes"]
    assert blue_recipe["calibrated"] and near_blue_recipe["calibrated"]
    assert blue_recipe["ratios"] == near_blue_recipe["ratios"] == [0.37, 0.63]
    assert near_blue_recipe["delta_e"] <= baseline["recipes"][1]["delta_e"] + 2
    assert manual == baseline["recipes"][2]


@pytest.mark.parametrize(
    "invalid",
    [
        {"prefer_fewer_filaments": "true"},
        {"prefer_fewer_filaments": 1},
        {"max_extra_delta_e": True},
        {"max_extra_delta_e": "2"},
        {"max_extra_delta_e": float("nan")},
        {"max_extra_delta_e": float("inf")},
        {"max_extra_delta_e": -0.1},
        {"max_extra_delta_e": 5.1},
    ],
)
def test_invalid_preference_settings_are_rejected(invalid):
    with pytest.raises(ValidationError):
        SolveInput.model_validate(
            {
                "targets": ["#000000"],
                "filaments": [{"name": "Black", "hex": "#000000"}],
                **invalid,
            }
        )
