import math

import pytest

from spoolsense_chroma.colors import Lab, delta_e_2000, hex_to_lab, lab_to_hex
from spoolsense_chroma.limits import MAX_FILAMENTS
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.solver import solve_recipes


def test_plain_filament_wins_equal_matches_in_slot_order():
    black, red = map(hex_to_lab, ["000000", "FF0000"])
    (recipe,) = solve_recipes([red], [black, red, red])
    assert recipe == {
        "indices": [1],
        "ratios": [1],
        "predicted_lab": list(red),
        "predicted_hex": "#FF0000",
        "delta_e": 0,
        "out_of_gamut": False,
    }


def test_quantized_triple_and_component_limit():
    filaments = [Lab(50, 0, 0), Lab(50, 100, 0), Lab(50, 0, 100)]
    target = Lab(50, 40, 40)
    (exact,) = solve_recipes([target], filaments, step_percent=20)
    assert exact["indices"] == [0, 1, 2]
    assert exact["ratios"] == pytest.approx([0.2, 0.4, 0.4])
    assert exact["predicted_lab"] == pytest.approx(target)
    assert exact["delta_e"] == pytest.approx(0, abs=1e-10)
    (limited,) = solve_recipes([target], filaments, max_components=2)
    assert len(limited["indices"]) <= 2
    assert limited["delta_e"] > 0


def test_prediction_and_error_use_original_lab_at_requested_grid():
    first, second = Lab(50, 100, 0), Lab(50, 200, 0)
    target = Lab(50, 171, 0)
    (recipe,) = solve_recipes([target], [first, second], step_percent=25)
    predicted = Lab(50, 175, 0)
    assert recipe["indices"] == [0, 1]
    assert recipe["ratios"] == [0.25, 0.75]
    assert recipe["predicted_lab"] == pytest.approx(predicted)
    assert recipe["predicted_hex"] == lab_to_hex(predicted)
    assert recipe["delta_e"] == pytest.approx(delta_e_2000(predicted, target))
    assert recipe["out_of_gamut"] is False


def test_seven_slots_and_distant_target_in_input_order():
    filaments = [Lab(0, 0, 0)] * 6 + [Lab(0, 1, 0)]
    recipes = solve_recipes([Lab(100, 0, 0), filaments[6]], filaments)
    assert recipes[0]["out_of_gamut"] is True
    assert recipes[0]["delta_e"] > 15
    assert recipes[1]["indices"] == [6]
    assert recipes[1]["delta_e"] == 0


@pytest.mark.parametrize("count", [9, MAX_FILAMENTS])
def test_highest_physical_slots_can_win_alone_or_in_a_mix(count):
    first, last = Lab(50, -100, 0), Lab(50, 100, 0)
    filaments = [Lab(0, 0, 0)] * (count - 2) + [first, last]
    solid, mixed = solve_recipes([last, Lab(50, 0, 0)], filaments)
    assert solid["indices"] == [count - 1]
    assert solid["delta_e"] == 0
    assert mixed["indices"] == [count - 2, count - 1]
    assert mixed["ratios"] == [0.5, 0.5]
    assert mixed["delta_e"] == 0


def test_custom_model_evaluates_each_recipe_once_for_all_targets():
    first, second = Lab(0, 0, 0), Lab(100, 0, 0)

    class AlternateModel:
        def __init__(self):
            self.calls = []

        def predict(self, filaments, ratios):
            self.calls.append((tuple(filaments), tuple(ratios)))
            if len(filaments) == 1:
                return filaments[0]
            return Lab(100 * ratios[0] ** 2, 20, 0)

    model = AlternateModel()
    targets = [Lab(25, 20, 0), Lab(6.25, 20, 0)]
    recipes = solve_recipes(targets, [first, second], step_percent=25, model=model)
    assert [recipe["delta_e"] for recipe in recipes] == [0, 0]
    assert [recipe["ratios"] for recipe in recipes] == [[0.5, 0.5], [0.25, 0.75]]
    assert len(set(model.calls)) == len(model.calls) == 5


@pytest.mark.parametrize("step", [0, 1, 8, 100, True, 10.0])
def test_invalid_grid(step):
    with pytest.raises(ValueError, match="step_percent"):
        solve_recipes([], [Lab(50, 0, 0)], step_percent=step)


@pytest.mark.parametrize("size", [0, 4, False, 2.5])
def test_invalid_component_limit(size):
    with pytest.raises(ValueError, match="max_components"):
        solve_recipes([], [Lab(50, 0, 0)], max_components=size)


@pytest.mark.parametrize(
    ("targets", "filaments"),
    [
        ([], []),
        ([], [Lab(50, 0, 0)] * (MAX_FILAMENTS + 1)),
        ([Lab(101, 0, 0)], [Lab(50, 0, 0)]),
        ([], [Lab(0, math.nan, 0)]),
    ],
)
def test_invalid_colors(targets, filaments):
    with pytest.raises(ValueError):
        solve_recipes(targets, filaments)


def test_empty_targets():
    assert solve_recipes([], [Lab(50, 0, 0)]) == []


def test_five_percent_grid_respects_slicer_minimum_share():
    class RecordingModel:
        def __init__(self):
            self.ratios = []

        def predict(self, filaments, ratios):
            self.ratios.append(ratios)
            return filaments[0]

    model = RecordingModel()
    solve_recipes(
        [Lab(40, 0, 0)], [Lab(0, 0, 0), Lab(100, 0, 0)], step_percent=5, model=model
    )
    assert all(min(ratios) >= 0.1 for ratios in model.ratios)
    assert [0.15, 0.85] in model.ratios
    assert len(model.ratios) == 19


def test_layer_model_finds_expected_quantized_recipe():
    black, white = Lab(0, 0, 0), Lab(100, 0, 0)
    (recipe,) = solve_recipes(
        [Lab(42, 0, 0)], [black, white], step_percent=25, model=YuleNielsenMixingModel()
    )
    assert recipe["indices"] == [0, 1]
    assert recipe["ratios"] == [0.5, 0.5]
    assert recipe["delta_e"] == pytest.approx(0, abs=1e-10)
