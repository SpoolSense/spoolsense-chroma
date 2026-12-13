import math
from colorsys import hsv_to_rgb, rgb_to_hsv

import pytest

from spoolsense_chroma.colors import hex_to_lab, hex_to_srgb, lab_to_srgb, srgb_to_lab
from spoolsense_chroma.mixing import PrusaLayerMixingModel, YuleNielsenMixingModel
from spoolsense_chroma.scanner_mixing import (
    SCANNER_LAYER_MODEL_ID,
    ScannerSidewallLayerModel,
)
from spoolsense_chroma.solver import evaluate_recipe


def transformed_color(hex_color):
    h, s, v = rgb_to_hsv(*hex_to_srgb(hex_color))
    return srgb_to_lab(hsv_to_rgb(h, min(s**0.25, 3 * s), min(v**0.5, 3 * v)))


@pytest.mark.parametrize(
    ("td_mm", "slots", "ratios"),
    [
        ([0, 1.4, 4.1], [0, 1], [0.4, 0.6]),
        ([0.1, 1.4, 4.1], [2, 0, 1], [0.5, 0.25, 0.25]),
        ([2.9, 2.9, 2.9], [0, 1, 2], [0.2, 0.3, 0.5]),
    ],
)
def test_matches_prusa_layer_predictions_with_shared_transform_and_td(
    td_mm, slots, ratios
):
    hex_colors = ["#0F161F", "#369BFF", "#FFFFBF"]
    colors = list(map(hex_to_lab, hex_colors))
    transformed = [transformed_color(hex_colors[i]) for i in slots]
    transmissions = [0.05 ** (0.2 / td_mm[i]) if td_mm[i] else 0.0 for i in slots]
    mean_transmission = sum(
        weight * transmission for weight, transmission in zip(ratios, transmissions)
    )
    optical = [
        weight * (1 + 0.5 * (mean_transmission - transmission))
        for weight, transmission in zip(ratios, transmissions)
    ]
    expected = PrusaLayerMixingModel().predict(transformed, optical)

    model = ScannerSidewallLayerModel(td_mm)
    result = evaluate_recipe(expected, colors, slots, ratios, model=model)
    assert SCANNER_LAYER_MODEL_ID == "td1s-layer-v1"
    assert model.source(slots, ratios) == "td1s-sidewall"
    assert result["predicted_lab"] == pytest.approx(expected, abs=1e-11)
    assert result["indices"] == slots
    assert result["ratios"] == ratios
    reversed_prediction = model.predict_recipe(
        [colors[i] for i in slots[::-1]], slots[::-1], ratios[::-1]
    )
    assert reversed_prediction == pytest.approx(expected, abs=1e-11)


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
def test_pure_color_keeps_transformed_endpoint(color, expected):
    prediction = ScannerSidewallLayerModel([0]).predict_recipe(
        [hex_to_lab(color)], [0], [1]
    )
    assert lab_to_srgb(prediction) == pytest.approx(expected, abs=1e-12)


def test_unknown_td_uses_exact_untransformed_baseline_and_ignores_zero_shares():
    colors = list(map(hex_to_lab, ["#0F161F", "#369BFF", "#FFFFBF"]))
    model = ScannerSidewallLayerModel([None, 0, 4.1])
    ratios = [0.6, 0.1, 0.3]
    assert model.source([0, 1, 2], ratios) == "color-only-missing-td"
    assert model.predict_recipe(
        colors, [0, 1, 2], ratios
    ) == YuleNielsenMixingModel().predict(colors, ratios)

    assert model.source([0, 1, 2], [0, 1, 3]) == "td1s-sidewall"
    assert model.predict_recipe(colors, [0, 1, 2], [0, 1, 3]) == model.predict_recipe(
        colors[1:], [1, 2], [1, 3]
    )


def test_invalid_inputs_cannot_be_used_for_predictions():
    with pytest.raises(ValueError, match="TD must be finite and nonnegative"):
        ScannerSidewallLayerModel([True])
    model = ScannerSidewallLayerModel([0])
    colors = [hex_to_lab("#0F161F")]
    with pytest.raises(ValueError, match="slot indices"):
        model.predict_recipe(colors, [-1], [1])
    with pytest.raises(ValueError, match="ratios must be finite and nonnegative"):
        model.predict_recipe(colors, [0], [True])
