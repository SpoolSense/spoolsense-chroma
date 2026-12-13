import copy
import json
import math
import runpy
import sys
from hashlib import sha256
from pathlib import Path

import pytest

BENCHMARK_PATH = (
    Path(__file__).resolve().parents[1] / "tools" / "benchmark_white_response.py"
)
benchmark_tools = runpy.run_path(str(BENCHMARK_PATH))
benchmark = benchmark_tools["benchmark"]
predict_rgb = benchmark_tools["predict_rgb"]


@pytest.fixture
def dataset():
    palette = [
        {"slot": 4, "hex": "#000000"},
        {"slot": 1, "hex": "#C51543"},
        {"slot": 3, "hex": "#1B8ED2"},
        {"slot": 2, "hex": "#FFFFFF"},
    ]
    return {
        "schema_version": 1,
        "palette": palette,
        "white_slot": 2,
        "groups": [{"id": "white-a", "white_td_mm": 1.2, "samples": []}],
    }


def samples(dataset, factor):
    palette, white_slot = dataset["palette"], dataset["white_slot"]
    partner_fractions = {1: [0.2, 0.5, 0.8], 3: [0.3, 0.7], 4: [0.4]}
    return [
        {
            "sample_id": f"check-{slot}-{fraction}",
            "partner_slot": slot,
            "white_fraction": fraction,
            "camera_rgb": list(
                predict_rgb(palette, white_slot, slot, fraction, factor)
            ),
        }
        for slot, fractions in partner_fractions.items()
        for fraction in fractions
    ]


@pytest.fixture
def measured(dataset):
    dataset["groups"][0]["samples"] = samples(dataset, 0.4)
    return dataset


def test_prediction_uses_yule_nielsen_white_weight_and_preserves_pure_colors(dataset):
    palette = dataset["palette"]
    white_weight = (0.5 * 0.25) / ((0.5 * 0.25) + 0.5)
    linear_rgb = white_weight**3
    encoded = 255 * (1.055 * linear_rgb ** (1 / 2.4) - 0.055)

    assert predict_rgb(palette, 2, 4, 0.5, 0.25) == pytest.approx([encoded] * 3)
    assert predict_rgb(palette, 2, 1, 0, 2.0) == (197.0, 21.0, 67.0)
    assert predict_rgb(palette, 2, 1, 1, 0.02) == (255.0, 255.0, 255.0)


def test_recovers_independent_factors_with_low_held_out_error(measured):
    measured["groups"].append(
        {"id": "white-b", "white_td_mm": 1.2, "samples": samples(measured, 1.3)}
    )
    report = benchmark(measured)

    for group, expected in zip(report["groups"], (0.4, 1.3), strict=True):
        fit = group["fit"]
        held = group["leave_one_partner_out"]
        assert fit["factor"] == pytest.approx(expected, rel=0.005)
        assert not fit["at_grid_boundary"]
        assert fit["rmse"] < 0.2
        assert fit["baseline_rmse"] > fit["rmse"]
        assert held["sample_count"] == fit["sample_count"] == 6
        assert held["rmse"] < 0.2
        assert held["baseline_rmse"] == fit["baseline_rmse"]
        assert group["white_fraction_range"] == [0.2, 0.8]


def test_holds_out_every_sample_for_a_partner_and_pools_by_sample_count(measured):
    before = benchmark(measured)["groups"][0]["leave_one_partner_out"]
    for sample in measured["groups"][0]["samples"]:
        if sample["partner_slot"] == 1:
            sample["camera_rgb"] = [255, 255, 255]
    after = benchmark(measured)["groups"][0]["leave_one_partner_out"]

    first_before, first_after = before["folds"][0], after["folds"][0]
    assert first_before["partner_slot"] == first_after["partner_slot"] == 1
    assert first_before["fit"] == first_after["fit"]
    assert first_after["fit"]["sample_count"] == 3
    assert first_after["held"]["sample_count"] == 3
    assert first_after["held"]["rmse"] > first_before["held"]["rmse"]

    for metric in ("rmse", "baseline_rmse"):
        squared_total = sum(
            fold["held"]["sample_count"] * fold["held"][metric] ** 2
            for fold in after["folds"]
        )
        assert after[metric] == pytest.approx(math.sqrt(squared_total / 6))


def test_scoring_without_black_uses_black_family_as_holdout(measured):
    group = benchmark(measured)["groups"][0]
    black = group["without_black"]
    assert black == group["leave_one_partner_out"]["folds"][-1]
    assert black["partner_slot"] == 4
    assert black["fit"]["sample_count"] == 5
    assert black["held"]["sample_count"] == 1
    assert black["held"]["rmse"] < black["held"]["baseline_rmse"]

    for black_slot in (2, 9, None):
        report = benchmark(measured, black_slot=black_slot)
        assert report["black_slot"] is None
        assert report["groups"][0]["without_black"] is None

    measured["palette"].append({"slot": 5, "hex": "#AABBCC"})
    assert benchmark(measured, black_slot=5)["groups"][0]["without_black"] is None


def test_white_td_is_metadata_only(measured):
    report = benchmark(measured)
    measured["groups"][0]["white_td_mm"] = 20.0
    changed = benchmark(measured)

    assert changed["groups"][0]["white_td_mm"] == 20.0
    changed["groups"][0]["white_td_mm"] = 1.2
    assert changed == report


@pytest.mark.parametrize(("factor", "expected"), [(0.001, 0.02), (10, 2.0)])
def test_flags_factor_grid_boundary(dataset, factor, expected):
    dataset["groups"][0]["samples"] = samples(dataset, factor)
    fit = benchmark(dataset)["groups"][0]["fit"]

    assert fit["factor"] == expected
    assert fit["at_grid_boundary"]


def test_grid_includes_exact_baseline_and_prefers_it_for_a_flat_loss(dataset):
    dataset["groups"][0]["samples"] = samples(dataset, 1.0)
    fit = benchmark(dataset)["groups"][0]["fit"]
    assert fit["factor"] == 1.0
    assert fit["rmse"] == fit["baseline_rmse"] == 0.0

    for color in dataset["palette"]:
        color["hex"] = "#505050"
    flat = benchmark(dataset)["groups"][0]["fit"]
    assert flat["factor"] == 1.0
    assert not flat["at_grid_boundary"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("white_fraction", False),
        ("white_fraction", math.nan),
        ("white_fraction", 0),
        ("white_fraction", 1),
        ("white_fraction", 1.01),
        ("partner_slot", True),
        ("partner_slot", 1.0),
        ("partner_slot", 0),
        ("partner_slot", 2),
        ("partner_slot", 5),
        ("camera_rgb", [0, 0]),
        ("camera_rgb", [0, 0, True]),
        ("camera_rgb", [0, 0, math.inf]),
        ("camera_rgb", [0, 0, "30"]),
        ("camera_rgb", [0, 0, 256]),
    ],
)
def test_rejects_invalid_mixture_rows(measured, field, value):
    measured["groups"][0]["samples"][0][field] = value
    with pytest.raises(ValueError, match=field):
        benchmark(measured)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda data: data.update(schema_version=True), "schema_version"),
        (lambda data: data.update(white_slot=5), "white_slot"),
        (lambda data: data["palette"][0].update(slot=3), "duplicate slot"),
        (lambda data: data["palette"][0].update(slot=5), "palette entry slot"),
        (lambda data: data["palette"][0].update(hex="#FFF"), "six-digit hex"),
        (lambda data: data["groups"][0].update(white_td_mm=math.nan), "white_td_mm"),
        (lambda data: data["groups"][0].update(white_td_mm=False), "white_td_mm"),
        (
            lambda data: data["groups"].append(copy.deepcopy(data["groups"][0])),
            "duplicate group IDs",
        ),
        (
            lambda data: data["groups"][0]["samples"].pop(),
            "three distinct partner slots",
        ),
        (
            lambda data: data["groups"][0]["samples"].append(
                data["groups"][0]["samples"][0]
            ),
            "duplicate sample IDs",
        ),
    ],
)
def test_rejects_invalid_datasets(measured, mutate, message):
    mutate(measured)
    with pytest.raises(ValueError, match=message):
        benchmark(measured)


@pytest.mark.parametrize("factor", [0, -1, True, math.inf])
def test_predict_rejects_invalid_factor(dataset, factor):
    with pytest.raises(ValueError, match="factor"):
        predict_rgb(dataset["palette"], 2, 4, 0.5, factor)


def test_cli_report_hashes_input_and_script(measured, tmp_path, monkeypatch):
    input_path = tmp_path / "white-response-samples.json"
    output_path = tmp_path / "white-response-report.json"
    contents = json.dumps(measured).encode()
    input_path.write_bytes(contents)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(BENCHMARK_PATH), str(input_path), "--output", str(output_path)],
    )

    benchmark_tools["main"]()

    report = json.loads(output_path.read_bytes())
    assert report.pop("input_sha256") == sha256(contents).hexdigest()
    assert report.pop("code_sha256") == sha256(BENCHMARK_PATH.read_bytes()).hexdigest()
    assert report == benchmark(measured)


def test_cli_preserves_input_when_output_aliases_it(
    measured, tmp_path, monkeypatch, capsys
):
    input_path = tmp_path / "white-response-samples.json"
    output_path = tmp_path / "white-response-report.json"
    contents = json.dumps(measured).encode()
    input_path.write_bytes(contents)
    output_path.symlink_to(input_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(BENCHMARK_PATH), str(input_path), "--output", str(output_path)],
    )

    with pytest.raises(SystemExit) as error:
        benchmark_tools["main"]()

    assert error.value.code == 2
    assert "output must be a different file from input" in capsys.readouterr().err
    assert input_path.read_bytes() == contents
