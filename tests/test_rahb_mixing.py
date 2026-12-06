import math

import pytest

from spoolsense_chroma.colors import Lab, hex_to_lab, lab_to_hex
from spoolsense_chroma.rahb_mixing import RahbMixingModel
from spoolsense_chroma.solver import solve_recipes


# Byte results from the C++ FilamentMixerModel.hpp shipped in OrcaSlicer
# v2.5.3, using the ordered accumulation in FilamentMixer.cpp.
@pytest.mark.parametrize(
    ("colors", "ratios", "expected"),
    [
        (["002185", "FCD300"], [50, 50], "#2F8D38"),
        (["1144DD", "FC156C"], [37, 63], "#9F1485"),
        (["FFFFFF", "FFFFFF"], [1, 1], "#FFFFF9"),
        (["000000", "000000"], [1, 1], "#000600"),
        (["1144DD", "FC156C", "01D914"], [15, 35, 50], "#6F7240"),
        (["01D914", "FC156C", "1144DD"], [50, 35, 15], "#6B773B"),
        (["002185", "FFFFFF", "FCD300"], [1e308, 0, 1e308], "#2F8D38"),
    ],
)
def test_polynomial_reference_vectors(colors, ratios, expected):
    prediction = RahbMixingModel().predict([hex_to_lab(c) for c in colors], ratios)
    assert lab_to_hex(prediction) == expected


def test_single_active_slot_preserves_measured_lab_outside_srgb():
    swatch = Lab(48.125, 126.25, -104.75)
    assert RahbMixingModel().predict([Lab(95, 1, 1), swatch], [0, 18]) == swatch


@pytest.mark.parametrize(
    "ratios", [[], [1], [0, 0], [math.inf, 1], [1, math.nan], [-1, 3]]
)
def test_invalid_ratios(ratios):
    with pytest.raises(ValueError):
        RahbMixingModel().predict([Lab(20, 2, 2), Lab(80, 1, 1)], ratios)


def test_invalid_lab_in_zero_weight_slot():
    with pytest.raises(ValueError):
        RahbMixingModel().predict([Lab(15, 0, 0), Lab(110, 2, 2)], [1, 0])


def test_solver_selects_polynomial_reference_color():
    (result,) = solve_recipes(
        [hex_to_lab("2F8D38")],
        [hex_to_lab("002185"), hex_to_lab("FCD300")],
        model=RahbMixingModel(),
        step_percent=50,
    )
    assert result["indices"] == [0, 1]
    assert result["ratios"] == [0.5, 0.5]
    assert result["delta_e"] == pytest.approx(0)
