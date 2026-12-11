"""Scanner-only prediction through the same solve and export paths as the UI."""

import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import hex_to_lab
from spoolsense_chroma.planner import SolveInput, _solve
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.td_mixing import PredictionSettings


def request_body():
    return {
        "targets": ["#00AE42"],
        "filaments": [
            {"name": "Scanner blue", "hex": "#369BFF", "td_mm": 1.4},
            {"name": "Scanner yellow", "hex": "#FFFFBF", "td_mm": 4.1},
            {"name": "Scanner black", "hex": "#0F161F", "td_mm": 0.1},
        ],
        "prediction": {"mode": "td1s-sidewall"},
        "overrides": {"#00AE42": {"indices": [0, 1, 2], "ratios": [0.4, 0.5, 0.1]}},
    }


def test_scanner_prediction_needs_no_profile_and_preserves_raw_measurements():
    body = request_body()
    before = deepcopy(body)
    validated = SolveInput(**body)
    palette_before = [f.model_dump() for f in validated.filaments]
    result = _solve(validated)
    assert result["mix_model"] == "td1s-layer-v1"
    assert result["prediction"] == {"mode": "td1s-sidewall"}
    assert result["recipes"][0]["prediction_source"] == "td1s-sidewall"
    assert result["recipes"][0]["ratios"] == [0.4, 0.5, 0.1]
    assert [f.model_dump() for f in validated.filaments] == palette_before
    assert body == before
    assert "response_profile" not in result
    renamed = deepcopy(body)
    for i, filament in enumerate(renamed["filaments"]):
        filament.update(name=f"Different name {i}", manufacturer="Different brand")
    assert _solve(SolveInput(**renamed))["recipes"] == result["recipes"]


def test_td_affects_scanner_prediction_and_missing_td_falls_back():
    body = request_body()
    original = _solve(SolveInput(**body))["recipes"][0]
    body["filaments"][0]["td_mm"] = 8.0
    different_td = _solve(SolveInput(**body))["recipes"][0]
    assert different_td["predicted_hex"] != original["predicted_hex"]
    assert different_td["ratios"] == original["ratios"]
    body["filaments"][0]["td_mm"] = None
    fallback = _solve(SolveInput(**body))["recipes"][0]
    assert fallback["prediction_source"] == "color-only-missing-td"
    assert fallback["predicted_hex"] == fallback["color_only_comparison"]["predicted_hex"]


def test_single_filament_option_is_scored_without_replacing_the_recipe():
    body = request_body()
    result = _solve(SolveInput(**body))["recipes"][0]
    single = result["single_filament_alternative"]
    assert single["ratios"] == [1.0]
    assert len(single["indices"]) == 1
    assert result["ratios"] == [0.4, 0.5, 0.1]
    scores = []
    for slot in range(len(body["filaments"])):
        one = deepcopy(body)
        one["overrides"]["#00AE42"] = {"indices": [slot], "ratios": [1.0]}
        scores.append(_solve(SolveInput(**one))["recipes"][0]["delta_e"])
    assert single["delta_e"] == min(scores)
    body["overrides"]["#00AE42"] = {
        "indices": single["indices"], "ratios": single["ratios"]
    }
    selected = _solve(SolveInput(**body))["recipes"][0]
    assert selected["overridden"]
    assert selected["indices"] == single["indices"]
    assert selected["predicted_hex"] == single["predicted_hex"]


def test_scanner_uses_device_hex_even_if_independent_lab_is_present():
    body = request_body()
    expected = _solve(SolveInput(**body))["recipes"]
    for filament in body["filaments"]:
        filament.update(lab=list(hex_to_lab("#FF0000")), lab_provenance="measured")
    assert _solve(SolveInput(**body))["recipes"] == expected
    # Existing modes must still honor explicitly measured Lab.
    body["prediction"] = {"mode": "color-only"}
    result = _solve(SolveInput(**body))["recipes"][0]
    assert result["predicted_hex"] == "#FF0000"


def test_scanner_comparison_and_missing_td_fallback_report_hex_input_basis():
    body = {
        "targets": ["#FF0000"],
        "filaments": [
            {
                "name": "Scanner blue",
                "hex": "#0000FF",
                "lab": list(hex_to_lab("#FF0000")),
                "lab_provenance": "measured",
                "td_mm": 1.4,
            }
        ],
        "prediction": {"mode": "td1s-sidewall"},
    }
    scanner = _solve(SolveInput(**body))["recipes"][0]
    assert scanner["color_only_comparison"]["input_basis"] == "scanner-hex"
    assert scanner["color_only_comparison"]["predicted_hex"] == "#0000FF"

    body["filaments"][0]["td_mm"] = None
    fallback = _solve(SolveInput(**body))["recipes"][0]
    assert fallback["prediction_source"] == "color-only-missing-td"
    assert fallback["predicted_hex"] == "#0000FF"
    assert fallback["color_only_comparison"] == scanner["color_only_comparison"]

    body["prediction"] = {"mode": "color-only"}
    color_only = _solve(SolveInput(**body))["recipes"][0]
    assert color_only["color_only_comparison"]["input_basis"] == "palette"
    assert color_only["predicted_hex"] == "#FF0000"


@pytest.mark.parametrize("extra", [{"effective_path_mm": 0.3}, {"cross_band_fraction": 0.5}])
def test_fixed_scanner_model_rejects_unrecorded_tuning(extra):
    with pytest.raises(ValidationError):
        PredictionSettings(mode="td1s-sidewall", **extra)


def test_scanner_solve_and_exports_retain_version_inputs_and_physical_recipe(tmp_path):
    body = request_body()
    with TestClient(create_app(tmp_path / "test.sqlite3", public=True)) as http:
        solved = http.post("/api/solve", json=body)
        assert solved.status_code == 200, solved.text
        result = solved.json()
        settings = {**body, "slicer": "orca"}
        swatches = http.post("/api/swatches", json=settings)
        assert swatches.status_code == 200, swatches.text
        with ZipFile(io.BytesIO(swatches.content)) as bundle:
            key = json.loads(bundle.read("color-key.json"))
            assert key["prediction"] == body["prediction"]
            assert key["tiles"][0]["prediction_source"] == "td1s-sidewall"
            assert key["tiles"][0]["ratios"] == [0.4, 0.5, 0.1]
            model = bundle.read("chroma-test-swatches-ss_chroma.3mf")
        converted = http.post(
            "/api/convert",
            data={"settings": json.dumps(settings)},
            files={"file": ("fixture.3mf", swatch_3mf(body["targets"]), "model/3mf")},
        )
        assert converted.status_code == 200, converted.text
        for archive in (model, converted.content):
            with ZipFile(io.BytesIO(archive)) as z:
                metadata = json.loads(z.read("Metadata/chroma_prediction.json"))
            assert metadata["mix_model"] == "td1s-layer-v1"
            assert metadata["prediction"] == body["prediction"]
            assert metadata["recipes"] == result["recipes"]
            assert "response_profile" not in metadata
            assert [(f["hex"], f["td_mm"]) for f in metadata["filaments"]] == [
                (f["hex"], f["td_mm"]) for f in body["filaments"]
            ]
