import math

import pytest

from spoolsense_chroma.colors import Lab, hex_to_lab, hex_to_srgb, lab_to_hex
from spoolsense_chroma.mixing import (
    MixingModel,
    NaiveLabMixingModel,
    PrusaLayerMixingModel,
    YuleNielsenMixingModel,
)

MODEL: MixingModel = NaiveLabMixingModel()
FIRST = Lab(10, -40, 30)
SECOND = Lab(90, 20, -10)


@pytest.mark.parametrize("ratios", [[0.75, 0.25], [75, 25], [3, 1]])
def test_weighted_prediction(ratios):
    assert MODEL.predict([FIRST, SECOND], ratios) == pytest.approx(Lab(30, -25, 20))


def test_single_and_zero_weight_filaments():
    assert MODEL.predict([FIRST], [42]) == FIRST
    assert MODEL.predict([FIRST, SECOND], [0, 10]) == SECOND


def test_multiple_filaments_and_large_relative_weights():
    assert MODEL.predict([FIRST, FIRST, SECOND, SECOND], [1e308] * 4) == Lab(
        50, -10, 10
    )


@pytest.mark.parametrize(
    ("filaments", "ratios"),
    [
        ([], []),
        ([FIRST], []),
        ([FIRST], [1, 2]),
        ([FIRST], [0]),
        ([FIRST, SECOND], [-1, 2]),
        ([FIRST], [math.nan]),
        ([FIRST], [math.inf]),
        ([Lab(50, math.inf, 0)], [1]),
    ],
)
def test_invalid_recipes(filaments, ratios):
    with pytest.raises(ValueError):
        MODEL.predict(filaments, ratios)


@pytest.mark.parametrize(
    ("swatches", "expected"),
    [
        (["#009BC3", "#F6B921"], "#519E5F"),
        (["#16ABC9", "#3453AE"], "#256FA4"),
        (["#007A9B", "#423566", "#716C62"], "#3B4F5D"),
        (["#000000", "#FFFFFF"], "#3C3C3C"),
    ],
)
def test_prusa_layer_model_matches_reference_within_one_display_byte(
    swatches, expected
):
    # Expected colors come from Prusa's C++ implementation at 79565bb00733.
    prediction = PrusaLayerMixingModel().predict(
        list(map(hex_to_lab, swatches)), [1] * len(swatches)
    )
    assert hex_to_srgb(lab_to_hex(prediction)) == pytest.approx(
        hex_to_srgb(expected), abs=1.00001 / 255
    )


def test_prusa_layer_model_preserves_measured_single_filament():
    model = PrusaLayerMixingModel()
    measured = Lab(50.0, 108.25, 200.5)
    assert model.predict([measured], [42]) == measured
    assert model.predict([FIRST, measured, SECOND], [0, 42, 0]) == measured
    assert model.predict([measured, measured], [1, 1]) == measured


def test_prusa_layer_model_normalizes_weights_and_ignores_zero_components():
    model = PrusaLayerMixingModel()
    prediction = model.predict([FIRST, SECOND], [1, 1])
    assert model.predict([SECOND, FIRST], [1e308, 1e308]) == pytest.approx(prediction)
    assert model.predict([FIRST, Lab(100, 0, 0), SECOND], [0.5, 0, 0.5]) == prediction


def test_prusa_layer_model_bounds_dark_mixes():
    model = PrusaLayerMixingModel()
    prediction = model.predict([Lab(0, 0, 0), Lab(0.1, 0, 0)], [1, 1])
    assert prediction == pytest.approx(Lab(0, 0, 0), abs=1e-10)


def test_yule_nielsen_halftone_uses_linear_light_and_n3():
    # Equal black and white give linear intensity (0.5 ** 3) on each channel.
    # CIELAB lightness is therefore 116 * 0.5 - 16.
    gray = YuleNielsenMixingModel().predict([Lab(0, 0, 0), Lab(100, 0, 0)], [1, 1])
    assert gray == pytest.approx(Lab(42, 0, 0), abs=1e-10)
