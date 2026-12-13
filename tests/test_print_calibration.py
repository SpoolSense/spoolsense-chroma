import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from spoolsense_chroma.colors import Lab, delta_e_2000
from spoolsense_chroma.print_calibration import (
    PrintCalibrationProfile,
    PrintContext,
    build_lookup,
    evaluate_profile,
    profile_from_key,
)
from spoolsense_chroma.swatches import swatch_bundle

PALETTE = [
    {"name": "Synthetic black", "hex": "000000"},
    {"name": "Synthetic white", "hex": "ffffff"},
]
CONTEXT = {
    "printer": "Test printer",
    "process": "Test process",
    "nozzle_mm": 0.4,
    "layer_height_mm": 0.2,
    "slicer": "orca",
    "spool_ids": ["test:spool:a", "test:spool:b"],
}


def observation(run, role, lab, indices=None, ratios=None):
    return {
        "indices": [0, 1] if indices is None else indices,
        "ratios": [0.37, 0.63] if ratios is None else ratios,
        "lab": lab,
        "print_run": run,
        "role": role,
    }


def data():
    return {
        "schema_version": 1,
        "name": "Synthetic test fixture",
        "instrument": "Test fixture",
        "illuminant": "D65",
        "observer": "2",
        "context": deepcopy(CONTEXT),
        "filaments": deepcopy(PALETTE),
        "samples": [
            observation("run-a", "lookup", [10, 2, -4]),
            observation("run-b", "lookup", [20, 6, -6], [1, 0], [0.63, 0.37]),
            observation("run-c", "holdout", [25, 12, -8]),
            observation("run-c", "holdout", [95, 1, -2], [1], [1]),
        ],
    }


def test_profile_roundtrip_exact_matches_replicates_and_off_grid_candidates():
    raw = data()
    profile = PrintCalibrationProfile.model_validate(raw)
    restored = PrintCalibrationProfile.model_validate_json(profile.model_dump_json())
    assert restored == profile
    assert restored.filaments[0]["manufacturer"] == "Manual"
    assert restored.filaments[1]["hex"] == "#FFFFFF"
    lookup = build_lookup(restored, PALETTE, PrintContext(**CONTEXT))
    assert lookup([0, 1], [0.37, 0.63]) == Lab(15, 4, -5)
    assert lookup([1, 0], [0.63, 0.37]) == Lab(15, 4, -5)
    assert lookup([0, 1], [0.63, 0.37]) is None
    assert lookup([0, 1], [0.369, 0.631]) is None
    assert lookup([1], [1]) is None
    assert lookup([False, True], [0.37, 0.63]) is None
    assert lookup([0, 1], [float("nan"), 0.63]) is None
    assert lookup.recipes == [{"indices": [0, 1], "ratios": [0.37, 0.63]}]
    assert raw == data()


@pytest.mark.parametrize(
    "changes",
    [
        {"slicer": "bambu"},
        {"printer": "other"},
        {"process": "new"},
        {"nozzle_mm": 0.6},
        {"layer_height_mm": 0.18},
        {"spool_ids": ["test:spool:b", "test:spool:a"]},
        {"spool_ids": ["test:spool:a", "test:spool:c"]},
    ],
)
def test_print_context_must_match_every_component(changes):
    profile = PrintCalibrationProfile.model_validate(data())
    with pytest.raises(ValueError, match="context"):
        build_lookup(profile, PALETTE, PrintContext.model_validate(CONTEXT | changes))


@pytest.mark.parametrize(
    "filaments",
    [
        list(reversed(PALETTE)),
        [PALETTE[0]],
        [PALETTE[0], PALETTE[1] | {"material": "PETG"}],
        [PALETTE[0], PALETTE[1] | {"td_mm": 0}],
        [PALETTE[0] | {"hex": "010101"}, PALETTE[1]],
    ],
)
def test_palette_mismatch_never_silently_uses_lookup(filaments):
    profile = PrintCalibrationProfile.model_validate(data())
    with pytest.raises(ValueError, match="palette differs"):
        build_lookup(profile, filaments, profile.context)


def test_held_out_scoring_pairs_the_same_covered_observations():
    profile = PrintCalibrationProfile.model_validate(data())
    report = evaluate_profile(profile)
    assert report["lookup_runs"] == 2 and report["lookup_samples"] == 2
    assert report["lookup_recipes"] == report["holdout_runs"] == 1
    assert report["holdout_samples"] == 2
    assert report["covered_holdout_samples"] == report["uncovered_holdout_samples"] == 1
    matched, missed = report["holdout"]
    assert matched["lookup_replicates"] == 2 and matched["lookup_lab"] == [15, 4, -5]
    assert matched["measured_lab"] == [25, 12, -8]
    assert report["paired_lookup_median_delta_e_2000"] == pytest.approx(
        delta_e_2000(Lab(15, 4, -5), Lab(25, 12, -8))
    )
    assert (
        report["paired_baseline_median_delta_e_2000"]
        == matched["baseline_delta_e_2000"]
    )
    assert (
        report["uncovered_baseline_median_delta_e_2000"]
        == missed["baseline_delta_e_2000"]
    )
    assert missed["lookup_replicates"] == 0 and missed["lookup_delta_e_2000"] is None
    assert missed["baseline_lab"] == pytest.approx([100, 0, 0], abs=1e-7)
    json.dumps(report, allow_nan=False)


def test_no_holdout_means_no_accuracy_statistic():
    raw = data()
    raw["samples"] = raw["samples"][:2]
    report = evaluate_profile(PrintCalibrationProfile.model_validate(raw))
    assert report["holdout"] == []
    assert report["holdout_runs"] == 0
    assert all(report[k] is None for k in report if "median" in k)


def test_measured_component_lab_used_for_holdout_baseline():
    raw = data()
    raw["filaments"][1]["lab"] = [87, 2, 2]
    profile = PrintCalibrationProfile.model_validate(raw)
    assert evaluate_profile(profile)["holdout"][-1]["baseline_lab"] == [87, 2, 2]


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": True},
        {"schema_version": 2},
        {"illuminant": "D50"},
        {"observer": 2},
        {"name": " "},
        {"instrument": ""},
        {"samples": []},
        {"filaments": []},
        {"unknown": 1},
        {"context": CONTEXT | {"nozzle_mm": True}},
        {"context": CONTEXT | {"layer_height_mm": float("inf")}},
        {"context": CONTEXT | {"spool_ids": ["only-one"]}},
    ],
)
def test_invalid_profile(change):
    with pytest.raises(ValueError):
        PrintCalibrationProfile.model_validate(data() | change)


@pytest.mark.parametrize(
    "change",
    [
        {"lab": [40, float("inf"), 0]},
        {"lab": [True, 0, 0]},
        {"lab": [101, 0, 0]},
        {"lab": [0, 0]},
        {"indices": [0, 0]},
        {"indices": [0, 2]},
        {"indices": [True, 1]},
        {"indices": [-1, 0]},
        {"ratios": [0.3, 0.6]},
        {"ratios": [0.05, 0.95]},
        {"ratios": [0.375, 0.625]},
        {"ratios": [True, 0.5]},
        {"role": "unused"},
        {"print_run": ""},
    ],
)
def test_invalid_sample(change):
    raw = data()
    raw["samples"][0].update(change)
    with pytest.raises(ValidationError):
        PrintCalibrationProfile.model_validate(raw)


def test_holdouts_are_reserved_by_print_run_and_duplicates_are_detected_after_slot_sort():
    raw = data()
    raw["samples"][2]["print_run"] = "run-a"
    with pytest.raises(ValueError, match="separate print runs"):
        PrintCalibrationProfile.model_validate(raw)
    raw = data()
    raw["samples"][1]["print_run"] = "run-a"
    with pytest.raises(ValueError, match="one measurement"):
        PrintCalibrationProfile.model_validate(raw)
    raw = data()
    raw["samples"] = raw["samples"][2:]
    with pytest.raises(ValueError, match="at least one"):
        PrintCalibrationProfile.model_validate(raw)


def exported_key():
    recipes = [
        {
            "indices": [0, 1],
            "ratios": [0.37, 0.63],
            "predicted_hex": "#111111",
            "predicted_lab": [1, 2, 3],
            "delta_e": 29.0,
            "out_of_gamut": True,
        },
        {
            "indices": [1],
            "ratios": [1.0],
            "predicted_hex": "#ffffff",
            "predicted_lab": [100, 0, 0],
            "delta_e": 0.0,
            "out_of_gamut": False,
        },
    ]
    zip_bytes = swatch_bundle(
        PALETTE,
        recipes,
        ["#444444", "#FFFFFF"],
        target="orca",
        warnings=[],
        mix_model="yule-nielsen-n3",
    )
    with ZipFile(io.BytesIO(zip_bytes)) as archive:
        return json.loads(archive.read("color-key.json"))


def test_actual_legacy_export_key_maps_by_tile_number_and_never_uses_predictions():
    key = exported_key()
    key["tiles"].reverse()
    observations = [
        {
            "tile_number": 1,
            "lab": [68.0, -3.0, 1.0],
            "role": "lookup",
            "print_run": "test-a",
        }
    ]
    profile = profile_from_key(
        key,
        name="Test profile",
        context=PrintContext(**CONTEXT),
        instrument="Test instrument",
        observations=observations,
    )
    assert profile.illuminant == "D65" and profile.observer == "2"
    assert len(profile.samples) == 1
    assert profile.samples[0].indices == [0, 1]
    assert profile.samples[0].lab == (68.0, -3.0, 1.0)
    assert profile.samples[0].ratios == [0.37, 0.63]
    key["tiles"][1]["predicted_lab"] = [2, 0, 0]
    assert (
        profile_from_key(
            key,
            name="Test profile",
            context=PrintContext(**CONTEXT),
            instrument="Test instrument",
            observations=observations,
        )
        == profile
    )


@pytest.mark.parametrize(
    "case",
    [
        "key_slicer",
        "slot_order",
        "tile_number",
        "missing_tile",
        "bad_unmeasured_recipe",
        "no_measurement",
        "reference_chart",
    ],
)
def test_invalid_swatch_imports(case):
    key = exported_key()
    observed = {
        "tile_number": 1,
        "role": "lookup",
        "print_run": "run-a",
        "lab": [40, 0, 0],
    }
    if case == "key_slicer":
        key["slicer"] = "bambu"
    elif case == "slot_order":
        key["filaments"].reverse()
    elif case == "tile_number":
        key["tiles"][1]["number"] = 1
    elif case == "missing_tile":
        observed["tile_number"] = 3
    elif case == "bad_unmeasured_recipe":
        key["tiles"][1]["ratios"] = [0.5]
    elif case == "no_measurement":
        del observed["lab"]
    else:
        key = {
            "title": "Chroma color reference",
            "tiles": [{"number": 1, "name": "Cyan", "hex": "#159EBB"}],
        }
    with pytest.raises(ValueError):
        profile_from_key(
            key,
            name="Test",
            context=PrintContext(**CONTEXT),
            instrument="Test fixture",
            observations=[observed],
        )
