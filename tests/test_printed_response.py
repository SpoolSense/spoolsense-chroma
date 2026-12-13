import io
import json
from copy import deepcopy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from spoolsense_chroma.app import create_app
from spoolsense_chroma.colors import hex_to_lab, lab_to_hex
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.planner import SolveInput, _solve
from spoolsense_chroma.reader import CORE
from spoolsense_chroma.response_profile import PrintedResponseProfile
from spoolsense_chroma.swatches import swatch_3mf
from spoolsense_chroma.writer import MODEL


@pytest.fixture
def settings():
    filaments = [
        {"name": "Fixture first", "hex": "#CCCCCC", "td_mm": 1.0},
        {"name": "Fixture second", "hex": "#CCCCCC", "td_mm": 3.0},
    ]
    context = {
        "printer": "Example printer",
        "process": "Example sidewall process",
        "nozzle_mm": 0.4,
        "layer_height_mm": 0.2,
        "slicer": "orca",
        "spool_ids": ["fixture-first", "fixture-second"],
    }
    return {
        "targets": ["#808080"],
        "filaments": filaments,
        "prediction": {"mode": "spool-response"},
        "response_profile": {
            "schema_version": 1,
            "model": "spool-response-n3-v1",
            "provenance": "camera-estimate",
            "name": "Example response",
            "evidence": "Fixture sidewall patches",
            "context": deepcopy(context),
            "filaments": deepcopy(filaments),
            "response": [
                {"hex": "#102030", "optical_factor": 2.0},
                {"hex": "#E8F0F8", "optical_factor": 1.0},
            ],
        },
        "print_context": context,
        "overrides": {"#808080": {"indices": [0, 1], "ratios": [0.3, 0.7]}},
    }


def test_response_uses_ordered_camera_endpoints_and_preserves_raw_palette(settings):
    settings["filaments"][0]["name"] = "Renamed display label"
    body = SolveInput.model_validate(settings)
    assert SolveInput.model_validate(body.model_dump(mode="json")) == body
    result = _solve(body)
    mixed = result["recipes"][0]
    expected = YuleNielsenMixingModel().predict(
        [hex_to_lab("#102030"), hex_to_lab("#E8F0F8")],
        [0.6, 0.7],
    )
    assert mixed["predicted_lab"] == pytest.approx(expected)
    assert mixed["prediction_source"] == "spool-response"
    assert mixed["ratios"] == [0.3, 0.7]
    assert mixed["color_only_comparison"]["predicted_hex"] == "#CCCCCC"
    assert body.filaments[0].hex == "#CCCCCC"
    settings["targets"] = [lab_to_hex(expected), "#102030"]
    settings["overrides"] = {}
    mixed, pure = _solve(SolveInput.model_validate(settings))["recipes"]
    assert mixed["ratios"] == [0.3, 0.7]
    assert pure["indices"] == [0] and pure["predicted_hex"] == "#102030"


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("provenance", "measured"),
        ("response", []),
        ("response", [{"hex": "#123456", "optical_factor": 1}]),
    ],
)
def test_profile_rejects_invalid_metadata_and_counts(settings, field, value):
    profile = settings["response_profile"]
    with pytest.raises(ValidationError):
        PrintedResponseProfile.model_validate({**profile, field: value})


@pytest.mark.parametrize(
    "factor", [0, 0.019, 51, "1.0", True, float("nan"), float("inf")]
)
def test_factor_must_be_a_bounded_positive_number(settings, factor):
    profile = settings["response_profile"]
    profile["response"][1]["optical_factor"] = factor
    with pytest.raises(ValidationError):
        PrintedResponseProfile.model_validate(profile)


@pytest.mark.parametrize(
    "edit",
    [
        lambda s: s.pop("response_profile"),
        lambda s: s.pop("print_context"),
        lambda s: s.update(prediction={"mode": "td-experimental"}),
        lambda s: s["prediction"].update(effective_path_mm=1.0),
        lambda s: s["print_context"].update(process="Other settings"),
        lambda s: s["print_context"]["spool_ids"].reverse(),
        lambda s: s["filaments"].reverse(),
        lambda s: s["filaments"][0].update(td_mm=None),
        lambda s: s["filaments"][0].update(hex="#BBBBBB"),
        lambda s: s["filaments"][0].update(manufacturer="Other manufacturer"),
        lambda s: s["filaments"][0].update(material="Other material"),
        lambda s: s["filaments"][0].update(lab=[60.0, 0.0, 0.0]),
    ],
)
def test_binding_rejects_incompatible_mode_context_or_palette(settings, edit):
    edit(settings)
    with pytest.raises(ValidationError):
        SolveInput.model_validate(settings)


def test_exact_measured_lookup_takes_precedence(settings):
    measured = list(hex_to_lab("#808080"))
    settings["calibration"] = {
        "schema_version": 1,
        "name": "Fixture measurements",
        "context": deepcopy(settings["print_context"]),
        "filaments": deepcopy(settings["filaments"]),
        "instrument": "Fixture colorimeter",
        "illuminant": "D65",
        "observer": "2",
        "samples": [
            {
                "indices": [0, 1],
                "ratios": [0.3, 0.7],
                "lab": measured,
                "print_run": "fixture-run",
                "role": "lookup",
            }
        ],
    }
    settings["targets"].append("#102030")
    result = _solve(SolveInput.model_validate(settings))
    assert result["mix_model"] == "spool-response-n3-v1+measured-lookup"
    exact, other = result["recipes"]
    assert exact["prediction_source"] == "measured-recipe"
    assert exact["predicted_lab"] == measured
    assert other["prediction_source"] == "spool-response"
    assert other["predicted_hex"] == "#102030"
    settings["calibration"]["context"]["process"] = "Other settings"
    with pytest.raises(ValidationError):
        SolveInput.model_validate(settings)


def test_solve_and_exports_preserve_profile_raw_slots_and_physical_recipe(
    settings, tmp_path
):
    with TestClient(create_app(tmp_path / "fixture.sqlite3", public=True)) as http:
        profile = http.post(
            "/api/response-profile/inspect", json=settings["response_profile"]
        )
        assert profile.status_code == 200, profile.text
        solved = http.post("/api/solve", json=settings)
        assert solved.status_code == 200, solved.text
        result = solved.json()
        assert result["prediction"] == {"mode": "spool-response"}
        assert result["response_profile"] == profile.json()
        assert result["print_context"] == settings["print_context"]
        assert (
            http.post("/api/swatches", json={**settings, "slicer": "bambu"}).status_code
            == 422
        )
        bundle = http.post("/api/swatches", json={**settings, "slicer": "orca"})
        assert bundle.status_code == 200
        with ZipFile(io.BytesIO(bundle.content)) as archive:
            key = json.loads(archive.read("color-key.json"))
            swatch = archive.read("chroma-test-swatches-ss_chroma.3mf")
        assert key["response_profile"] == profile.json()
        assert key["print_context"] == settings["print_context"]
        assert key["tiles"][0]["physical_slots"] == [1, 2]
        assert key["tiles"][0]["ratios"] == [0.3, 0.7]
        converted = http.post(
            "/api/convert",
            data={"settings": json.dumps({**settings, "slicer": "orca"})},
            files={
                "file": ("fixture.3mf", swatch_3mf(settings["targets"]), "model/3mf")
            },
        )
        assert converted.status_code == 200
        for content in (swatch, converted.content):
            with ZipFile(io.BytesIO(content)) as archive:
                metadata = json.loads(archive.read("Metadata/chroma_prediction.json"))
                model = ET.fromstring(archive.read(MODEL))
            assert metadata["response_profile"] == profile.json()
            assert metadata["print_context"] == settings["print_context"]
            assert metadata["recipes"] == result["recipes"]
            assert metadata["filaments"] == profile.json()["filaments"]
            config = model.find(f"{{{CORE}}}metadata[@name='orca_published_config']")
            fields = dict(line.split(" = ", 1) for line in config.text.splitlines())
            assert fields["filament_colour"].split(";")[:2] == ["#CCCCCC", "#CCCCCC"]
            assert fields["filament_mixed_sublayer_ratios"].split(";")[-1] == "0.3,0.7"
