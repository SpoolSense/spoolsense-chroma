import math
from importlib import import_module
from pathlib import Path

import pytest

from spoolsense_chroma.colors import hex_to_lab, hex_to_srgb, lab_to_srgb, srgb_to_lab
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.scanner_mixing import ScannerSidewallMixingModel

with pytest.MonkeyPatch.context() as path:
    path.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    scanner_benchmark = import_module("tools.benchmark_scanner_predictor")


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
def test_pure_prediction_bounds_gain_and_preserves_neutrals(color, expected):
    model = ScannerSidewallMixingModel([0.0])
    prediction = model.predict_recipe([hex_to_lab(color)], [0], [1.0])
    assert lab_to_srgb(prediction) == pytest.approx(expected, abs=1e-12)
    assert model.source([0], [1.0]) == "td1s-sidewall"


def test_prediction_uses_only_selected_colors_and_slot_td(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    model = ScannerSidewallMixingModel([0.4, 3.5, 2.8])
    colors = list(map(hex_to_lab, ("#18A92D", "#F49221", "#6D478C")))
    ratios = [0.5, 0.1, 0.4]
    original_colors = colors.copy()
    original_ratios = ratios.copy()
    prediction = model.predict_recipe(colors, [0, 1, 2], ratios)
    permuted = model.predict_recipe(
        [colors[2], colors[0], colors[1]], [2, 0, 1], [0.4, 0.5, 0.1]
    )
    assert permuted == pytest.approx(prediction, abs=1e-12)
    assert colors == original_colors
    assert ratios == original_ratios
    colors[2] = hex_to_lab("#524582")
    assert model.predict_recipe(colors, [0, 1, 2], ratios) != prediction


def test_unknown_td_falls_back_to_untransformed_color_only():
    colors = list(map(hex_to_lab, ("#E69F70", "#376F99", "#708490")))
    ratios = [0.1, 0.25, 0.65]
    model = ScannerSidewallMixingModel([None, 1.0, 3.1])
    baseline = YuleNielsenMixingModel()
    assert model.source([0, 1, 2], ratios) == "color-only-missing-td"
    assert model.predict_recipe(colors, [0, 1, 2], ratios) == baseline.predict(
        colors, ratios
    )
    assert model.source([0], [1.0]) == "color-only-missing-td"
    assert model.predict_recipe(colors[:1], [0], [1.0]) == colors[0]

    assert model.source([0, 1, 2], [0, 1, 2]) == "td1s-sidewall"
    assert model.predict_recipe(colors, [0, 1, 2], [0, 1, 2]) == (
        model.predict_recipe(colors[1:], [1, 2], [1, 2])
    )


def test_equal_colors_in_different_slots_keep_their_own_td():
    colors = list(map(hex_to_lab, ("#36384A", "#FFFFFF")))
    model = ScannerSidewallMixingModel([0.0, 4.1, 4.1])
    opaque_dark = model.predict_recipe(colors, [0, 1], [0.5, 0.5])
    clear_dark = model.predict_recipe(colors, [2, 1], [0.5, 0.5])
    assert opaque_dark.l < clear_dark.l
    assert model.source([0, 1], [0.5, 0.5]) == "td1s-sidewall"
    assert clear_dark != YuleNielsenMixingModel().predict(colors, [0.5, 0.5])


@pytest.mark.parametrize("td_mm", [[5e-324, 1e308], [0, 0], [1e308, 1e308]])
def test_extreme_finite_td_and_ratios_produce_finite_lab(td_mm):
    colors = list(map(hex_to_lab, ("#172A1C", "#FFFFFF")))
    model = ScannerSidewallMixingModel(td_mm)
    result = model.predict_recipe(colors, [0, 1], [1e308, 1e308])
    assert all(math.isfinite(channel) for channel in result)
    assert 0 <= result.l <= 100
    assert result == model.predict_recipe(colors, [0, 1], [1, 1])


@pytest.mark.parametrize("td", [True, "4.3", -1.0, math.inf, math.nan])
def test_invalid_td_is_rejected(td):
    with pytest.raises(ValueError, match="TD must be finite and nonnegative"):
        ScannerSidewallMixingModel([td])


@pytest.mark.parametrize(
    ("indices", "ratios", "message"),
    [
        ([0, -1], [0.5, 0.5], "slot indices"),
        ([0, 2], [0.5, 0.5], "slot indices"),
        ([0, True], [0.5, 0.5], "slot indices"),
        ([0, 1], [0.5], "slot indices"),
        ([0, 1], [0.5, -0.5], "ratios must be finite and nonnegative"),
        ([0, 1], [0.5, math.inf], "ratios must be finite and nonnegative"),
        ([0, 1], [0.5, True], "ratios must be finite and nonnegative"),
        ([0, 1], [0.5, "0.5"], "ratios must be finite and nonnegative"),
        ([0, 1], [0, 0], "at least one ratio must be positive"),
    ],
)
def test_invalid_recipe_is_rejected(indices, ratios, message):
    model = ScannerSidewallMixingModel([0.4, None])
    with pytest.raises(ValueError, match=message):
        model.source(indices, ratios)
    with pytest.raises(ValueError, match=message):
        model.predict_recipe([hex_to_lab("#10889A")] * 2, indices, ratios)


def test_matches_fixed_benchmark_trial_for_measured_colors():
    palette = ("#369BFF", "#FFFFBF", "#902F85", "#0F161F", "#FFFFFF", "#712032")
    colors = tuple(map(hex_to_srgb, palette))
    td_mm = (1.4, 4.1, 3.1, 0.1, 2.9, 4.3)
    parameters = scanner_benchmark.Parameters(0.25, 0.5, 6, 1.0)
    model = ScannerSidewallMixingModel(td_mm)
    recipes = [((slot,), (1.0,)) for slot in range(len(colors))] + [
        ((0, 3), (0.7, 0.3)),
        ((4, 2), (0.1, 0.9)),
        ((1, 5, 3), (0.2, 0.3, 0.5)),
        (tuple(range(len(colors))), (1 / len(colors),) * len(colors)),
    ]
    for slots, weights in recipes:
        selected = tuple(colors[slot] for slot in slots)
        expected = scanner_benchmark.predict_rgb(
            selected, tuple(td_mm[slot] for slot in slots), weights, parameters
        )
        predicted = model.predict_recipe(
            list(map(srgb_to_lab, selected)), slots, list(weights)
        )
        assert lab_to_srgb(predicted) == pytest.approx(expected, abs=1e-12, rel=1e-12)
