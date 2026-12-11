import copy
import math
from colorsys import hsv_to_rgb, rgb_to_hsv
from fractions import Fraction
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

from spoolsense_chroma.colors import hex_to_srgb, lab_to_srgb, srgb_to_lab
from spoolsense_chroma.td_mixing import PredictionSettings, TDSidewallMixingModel

with pytest.MonkeyPatch.context() as path:
    path.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    scanner = import_module("tools.benchmark_scanner_predictor")


def sample(sample_id, slots, ratios, camera_hex):
    return {
        "sample_id": sample_id,
        "physical_slots": slots,
        "ratios": ratios,
        "camera_hex": camera_hex,
    }


@pytest.fixture
def dataset():
    palette = [
        {"slot": slot, "hex": color, "td_mm": td, "name": f"Spool {slot}"}
        for slot, color, td in [
            (1, "#171820", 0.1),
            (2, "#A25179", 1.4),
            (3, "#418EEE", 4.3),
            (4, "#FFFFFF", 2.9),
        ]
    ]
    a_front = {
        "id": "A-front",
        "plate": "A",
        "filaments": palette,
        "samples": [
            sample("A1", [1], [1], "#171717"),
            sample("A2", [2], [1], "#9E294F"),
            sample("A3", [3], [1], "#1459BB"),
            sample("A4", [4], [1], "#BBBABB"),
            sample("A5", [1, 2], [0.3, 0.1], "#261420"),
            sample("A6", [2, 3], [1, 1], "#46235A"),
            sample("A7", [3, 4], [1, 1], "#90A4BA"),
        ],
    }
    a_back = copy.deepcopy(a_front)
    a_back["id"] = "A-back"
    a_back["samples"][-3].update(
        physical_slots=[2, 3, 1], ratios=[1, 0, 3], camera_hex="#341A26"
    )
    b_front = copy.deepcopy(a_front)
    b_front.update(id="B-front", plate="B")
    b_front["samples"] = [
        {**row, "sample_id": "B" + row["sample_id"][1:]}
        for row in b_front["samples"][:4]
    ] + [
        sample("B5", [2, 1], [25, 75], "#4D2639"),
        sample("B6", [1, 3], [2, 1], "#11214A"),
        sample("B7", [2, 4], [2, 1], "#B21868"),
    ]
    return {"schema_version": 1, "views": [a_front, a_back, b_front]}


def run(data):
    return scanner.benchmark(data, white_slot=4, black_slot=1)


def test_same_recipe_stays_in_one_fold_and_balances_photo_repeats(dataset):
    report = run(dataset)
    assert report["input_counts"]["mixed_tile_ids"] == 6
    assert report["input_counts"]["mixed_recipes"] == 5
    folds = report["grouped_recipe"]["folds"]
    recipe = scanner.Recipe((1, 2), (Fraction(3, 4), Fraction(1, 4)))
    held_key = {
        "physical_slots": recipe.slots,
        "ratios": tuple(map(str, recipe.weights)),
    }
    (fold,) = [fold for fold in folds if held_key in fold["held_recipes"]]
    assert fold["training_mixture_recipe_count"] == 4
    assert fold["test_mixtures"]["recipe_count"] == 1

    views = scanner._read_views(dataset, white_slot=4, black_slot=1)
    predicted = scanner._predict_grid(views[0].scanner, views[0].td_mm, recipe)[0]
    camera = []
    for view in views:
        white = next(row.camera for row in view.samples if row.slots == (4,))
        mixed = next(row.camera for row in view.samples if row.slots == (1, 2))
        target, _ = scanner._white_normalize(np.asarray(mixed), white)
        camera.append(np.mean(((predicted - target) * 255) ** 2))
    expected_rmse = math.sqrt(((camera[0] + camera[1]) / 2 + camera[2]) / 2)
    assert fold["test_mixtures"]["rmse"]["identity_n3"] == pytest.approx(expected_rmse)


def test_fixed_prediction_uses_scanner_rgb_and_td_only(dataset):
    original = dataset["views"][0]
    replacement = copy.deepcopy(original)
    replacement["id"] = "replacement-view"
    for filament in replacement["filaments"]:
        filament.update(name="Misleading spool name", manufacturer="Other brand")
    for index, row in enumerate(replacement["samples"]):
        row.update(camera_hex="#445566", sample_id=f"renamed-{index}")
    views = [
        scanner._read_views({"schema_version": 1, "views": [view]}, 4, 1)[0]
        for view in (original, replacement)
    ]
    recipe = scanner.Recipe((2, 3), (Fraction(1, 2), Fraction(1, 2)))
    expected, renamed = [
        scanner._predict_grid(view.scanner, view.td_mm, recipe) for view in views
    ]
    np.testing.assert_array_equal(expected, renamed)


def test_held_slot_controls_and_mixtures_cannot_change_fit(dataset):
    original = run(dataset)["leave_one_slot_out"]
    changed = copy.deepcopy(dataset)
    for view in changed["views"]:
        for row in view["samples"]:
            if 4 in row["physical_slots"]:
                row["camera_hex"] = "#111111"
    updated = run(changed)["leave_one_slot_out"]
    for report in (original, updated):
        assert {fold["held_slot"] for fold in report["white_normalized"]["folds"]} == {
            1,
            2,
            3,
        }
    before = original["raw"]["folds"][-1]
    after = updated["raw"]["folds"][-1]
    assert before["held_slot"] == after["held_slot"] == 4
    assert before["parameters"] == after["parameters"]
    assert before["training_mixture_rmse"] == after["training_mixture_rmse"]
    assert before["best_color_only_parameters"] == after["best_color_only_parameters"]
    assert before["best_color_only_parameters"]["td_fraction"] == 0
    assert (
        before["training_mixture_rmse_best_color_only"]
        == after["training_mixture_rmse_best_color_only"]
    )
    assert before["test_mixtures"] != after["test_mixtures"]
    assert before["held_pure_endpoint"] != after["held_pure_endpoint"]


def test_grouped_holdout_target_and_nonwhite_pure_never_select_parameters(dataset):
    original = run(dataset)
    for view in dataset["views"]:
        for row in view["samples"]:
            if row["sample_id"].endswith("5") or row["physical_slots"] == [1]:
                row["camera_hex"] = "#FFFFFF"
    changed = run(dataset)
    before = original["grouped_recipe"]["folds"][0]
    after = changed["grouped_recipe"]["folds"][0]
    assert before["held_recipes"] == [
        {"physical_slots": (1, 2), "ratios": ("3/4", "1/4")}
    ]
    assert before["parameters"] == after["parameters"]
    assert before["training_mixture_rmse"] == after["training_mixture_rmse"]
    assert before["test_mixtures"] != after["test_mixtures"]


@pytest.mark.parametrize("td_mm", [(0.3, 4.4), (0.3, None)])
def test_identity_td_baseline_matches_the_existing_model(td_mm):
    colors = tuple(map(hex_to_srgb, ("#AA9490", "#4466FA")))
    weights = (0.3, 0.7)
    model = TDSidewallMixingModel(
        list(td_mm), PredictionSettings(mode="td-experimental")
    )
    expected = lab_to_srgb(
        model.predict_recipe(list(map(srgb_to_lab, colors)), [0, 1], weights)
    )
    actual = scanner.predict_rgb(
        colors, td_mm, weights, scanner.BASELINES["identity_td_experimental"]
    )
    assert actual == pytest.approx(expected)


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#000000", (0, 0, 0)),
        ("#FFFFFF", (1, 1, 1)),
        ("#808080", (math.sqrt(128 / 255),) * 3),
        ("#FFFEFE", (1, 252 / 255, 252 / 255)),
        ("#010002", (3 / 255, 0, 6 / 255)),
    ],
)
def test_hsv_gain_limit_preserves_neutrals_and_bounds_near_zero(color, expected):
    actual = scanner.predict_rgb(
        (hex_to_srgb(color),), (1.4,), (1.0,), scanner.Parameters(0.25, 0.5, 6, 1.0)
    )
    assert actual == pytest.approx(expected)


def test_hsv_gain_limit_preserves_original_study_forecasts():
    colors = tuple(
        map(
            hex_to_srgb,
            ("#369BFF", "#FFFFBF", "#902F85", "#0F161F", "#FFFFFF", "#712032"),
        )
    )
    td_mm = (1.4, 4.1, 3.1, 0.1, 2.9, 4.3)
    recipes = [(slot,) for slot in range(6)] + [tuple(range(6))]
    for parameters in scanner.GRID:
        saturation, value, _, _ = parameters
        uncapped = colors
        if (saturation, value) != (1.0, 1.0):
            uncapped = tuple(
                hsv_to_rgb(h, s**saturation, v**value)
                for h, s, v in (rgb_to_hsv(*color) for color in colors)
            )
        identity = parameters._replace(saturation_exponent=1.0, value_exponent=1.0)
        for slots in recipes:
            actual_colors = tuple(colors[slot] for slot in slots)
            expected_colors = tuple(uncapped[slot] for slot in slots)
            td = tuple(td_mm[slot] for slot in slots)
            weights = (1 / len(slots),) * len(slots)
            actual = scanner.predict_rgb(actual_colors, td, weights, parameters)
            expected = scanner.predict_rgb(expected_colors, td, weights, identity)
            assert actual == expected


def test_rejects_empty_training_or_test_mixtures(dataset):
    dataset["views"] = dataset["views"][:1]
    dataset["views"][0]["samples"].pop()
    with pytest.raises(ValueError, match="fold 2 needs train and test mixtures"):
        run(dataset)
