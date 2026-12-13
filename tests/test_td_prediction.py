import io
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import Lab, hex_to_lab
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.planner import SolveInput, _solve
from spoolsense_chroma.solver import evaluate_recipe, solve_recipes
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.td_mixing import PredictionSettings, TDSidewallMixingModel

COLORS = list(map(hex_to_lab, ["#101820", "#FFFFFF", "#101820"]))


def model(tds, **options):
    return TDSidewallMixingModel(tds, PredictionSettings(**options))


def test_td_changes_prediction_without_changing_physical_recipe():
    baseline = YuleNielsenMixingModel().predict(COLORS[:2], [0.2, 0.8])
    td = model([0.1, 3.0])
    target = hex_to_lab("#C0C0C0")
    recipe = evaluate_recipe(target, COLORS[:2], [0, 1], [0.2, 0.8], model=td)
    assert recipe["predicted_lab"][0] < baseline.l
    assert recipe["ratios"] == [0.2, 0.8]
    assert recipe["indices"] == [0, 1]
    # Reversing both inputs must not change a physical mixture.
    assert td.predict_recipe([COLORS[i] for i in [1, 0]], [1, 0], [0.8, 0.2]) == pytest.approx(
        recipe["predicted_lab"]
    )


@pytest.mark.parametrize(
    "tds,options", [([2, 2], {}), ([0, 0], {}), ([0.1, 3], {"cross_band_fraction": 0})]
)
def test_equal_td_or_no_cross_band_transfer_recovers_baseline(tds, options):
    expected = YuleNielsenMixingModel().predict(COLORS[:2], [0.3, 0.7])
    assert model(tds, **options).predict_recipe([COLORS[i] for i in [0, 1]], [0, 1], [0.3, 0.7]) == pytest.approx(
        expected
    )


def test_unknown_zero_and_inactive_td_are_distinct():
    baseline = YuleNielsenMixingModel().predict(COLORS[:2], [0.3, 0.7])
    missing = model([None, 3])
    assert missing.predict_recipe([COLORS[i] for i in [0, 1]], [0, 1], [0.3, 0.7]) == baseline
    assert missing.source([0, 1], [0.3, 0.7]) == "color-only-missing-td"
    assert missing.predict_recipe([COLORS[i] for i in [0, 1]], [0, 1], [0, 1]) == COLORS[1]
    opaque = model([0, 3])
    assert opaque.source([0, 1], [0.3, 0.7]) == "td-experimental"
    assert opaque.predict_recipe([COLORS[i] for i in [0, 1]], [0, 1], [0.3, 0.7]).l < baseline.l


def test_duplicate_color_slots_keep_their_own_td():
    td = model([0, 3, 3])
    assert (
        td.predict_recipe([COLORS[i] for i in [0, 1]], [0, 1], [0.3, 0.7]).l
        < td.predict_recipe([COLORS[i] for i in [2, 1]], [2, 1], [0.3, 0.7]).l
    )
    assert td.predict_recipe([COLORS[i] for i in [0, 2]], [0, 2], [0.5, 0.5]) == COLORS[0]
    assert td.predict_recipe([COLORS[i] for i in [1]], [1], [1]) == COLORS[1]
    # Solver dispatch must retain indices, even when two slots share a Lab.
    expected = td.predict_recipe([COLORS[i] for i in [2, 1]], [2, 1], [0.5, 0.5])
    (recipe,) = solve_recipes([expected], COLORS, model=td, step_percent=50)
    assert recipe["indices"] == [1, 2]
    assert recipe["delta_e"] < 1e-8


@pytest.mark.parametrize("tds", [[5e-324, 1e308], [0, 0], [1e308, 1e308]])
def test_extreme_finite_td_is_bounded(tds):
    result = model(tds, effective_path_mm=5, cross_band_fraction=1).predict_recipe(
        COLORS[:2], [0, 1], [0.5, 0.5]
    )
    assert all(abs(x) < 200 for x in result)
    assert 0 <= result.l <= 100


@pytest.mark.parametrize(
    "settings",
    [
        {"mode": "unknown"},
        {"effective_path_mm": 0},
        {"effective_path_mm": 6},
        {"effective_path_mm": True},
        {"effective_path_mm": float("nan")},
        {"cross_band_fraction": -1},
        {"cross_band_fraction": 2},
        {"cross_band_fraction": float("inf")},
        {"cross_band_fraction": False},
    ],
)
def test_invalid_optical_assumptions_rejected(settings):
    with pytest.raises(ValidationError):
        PredictionSettings(**settings)


def body():
    return {
        "targets": ["#808080"],
        "filaments": [
            {"name": "Black fixture", "hex": "#101820", "td_mm": 0.1},
            {"name": "White fixture", "hex": "#FFFFFF", "td_mm": 3.0},
        ],
        "overrides": {"#808080": {"indices": [0, 1], "ratios": [0.4, 0.6]}},
    }


def test_default_is_unchanged_and_comparison_uses_same_recipe():
    settings = body()
    baseline = _solve(SolveInput(**settings))
    td = _solve(SolveInput(**settings, prediction={"mode": "td-experimental"}))
    assert baseline["mix_model"] == "yule-nielsen-n3"
    assert td["mix_model"] == "td-neighbor-v1"
    assert td["recipes"][0]["prediction_source"] == "td-experimental"
    assert (
        td["recipes"][0]["color_only_comparison"]["predicted_hex"]
        == baseline["recipes"][0]["predicted_hex"]
    )
    assert td["recipes"][0]["ratios"] == baseline["recipes"][0]["ratios"]
    assert (
        td["recipes"][0]["predicted_lab"][0]
        < baseline["recipes"][0]["predicted_lab"][0]
    )
    settings["filaments"][0]["td_mm"] = None
    fallback = _solve(SolveInput(**settings, prediction={"mode": "td-experimental"}))
    assert fallback["recipes"][0]["prediction_source"] == "color-only-missing-td"
    assert (
        fallback["recipes"][0]["predicted_hex"]
        == baseline["recipes"][0]["predicted_hex"]
    )
    assert any("missing TD" in w for w in fallback["warnings"])


def test_measured_lookup_precedes_td_model():
    td = model([0.1, 3])
    measured = Lab(42, 3, 8)
    result = evaluate_recipe(
        measured,
        COLORS[:2],
        [0, 1],
        [0.4, 0.6],
        model=td,
        measured_lookup=lambda *_: measured,
    )
    assert result["calibrated"] is True
    assert result["predicted_lab"] == list(measured)
    assert result["delta_e"] == 0


def test_api_and_exports_retain_assumptions_and_recipe_provenance(tmp_path):
    settings = {
        **body(),
        "prediction": {
            "mode": "td-experimental",
            "effective_path_mm": 0.3,
            "cross_band_fraction": 0.75,
        },
    }
    with TestClient(create_app(tmp_path / "data.sqlite3", public=True)) as http:
        solved = http.post("/api/solve", json=settings)
        assert solved.status_code == 200, solved.text
        result = solved.json()
        bundle = http.post("/api/swatches", json={**settings, "slicer": "orca"})
        assert bundle.status_code == 200, bundle.text
        with ZipFile(io.BytesIO(bundle.content)) as z:
            key = json.loads(z.read("color-key.json"))
            assert key["prediction"] == settings["prediction"]
            assert key["tiles"][0]["prediction_source"] == "td-experimental"
            assert key["tiles"][0]["ratios"] == [0.4, 0.6]
            converted = z.read("chroma-test-swatches-ss_chroma.3mf")
        with ZipFile(io.BytesIO(converted)) as z:
            audit = json.loads(z.read("Metadata/chroma_prediction.json"))
            assert audit["prediction"] == settings["prediction"]
            assert audit["mix_model"] == "td-neighbor-v1"
            assert audit["recipes"] == result["recipes"]
        exported = http.post(
            "/api/convert",
            data={"settings": json.dumps({**settings, "slicer": "orca"})},
            files={
                "file": ("fixture.3mf", swatch_3mf(settings["targets"]), "model/3mf")
            },
        )
        assert exported.status_code == 200, exported.text
        with ZipFile(io.BytesIO(exported.content)) as z:
            assert (
                json.loads(z.read("Metadata/chroma_prediction.json"))["recipes"]
                == result["recipes"]
            )
        rejected = http.post("/api/advisor", json=settings)
        assert rejected.status_code == 422
        assert "requires color-only" in rejected.text


def test_selected_colors_are_used_without_a_cached_palette():
    td = model([0.1, 3])
    assert td.predict_recipe([COLORS[1]], [0], [1]) == COLORS[1]
    with pytest.raises(ValueError, match="slot indices"):
        td.predict_recipe(COLORS[:2], [0, 9], [0.5, 0.5])


def test_missing_td_fallback_preserves_exact_baseline():
    shares = [0.1, 0.25, 0.65]
    expected = YuleNielsenMixingModel().predict(COLORS, shares)
    assert model([None, None, None]).predict_recipe(COLORS, [0, 1, 2], shares) == expected
