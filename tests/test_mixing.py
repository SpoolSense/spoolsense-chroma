import math

import pytest

from spoolsense_chroma.colors import Lab
from spoolsense_chroma.mixing import MixingModel, NaiveLabMixingModel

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
