import copy
import json
import math
import runpy
import sys
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from spoolsense_chroma.colors import hex_to_lab, lab_to_hex
from spoolsense_chroma.mixing import YuleNielsenMixingModel
from spoolsense_chroma.td_mixing import PredictionSettings, TDSidewallMixingModel

BENCHMARK_PATH = (
    Path(__file__).resolve().parents[1] / "tools" / "benchmark_sidewalls.py"
)
benchmark_tools = runpy.run_path(str(BENCHMARK_PATH))
benchmark = benchmark_tools["benchmark"]


def sample(sample_id, slots, ratios, camera_hex):
    return {
        "sample_id": sample_id,
        "physical_slots": slots,
        "ratios": ratios,
        "camera_hex": camera_hex,
    }


@pytest.fixture
def dataset():
    return {
        "schema_version": 1,
        "views": [
            {
                "id": "plate-a-front",
                "plate": "A",
                "filaments": [
                    {"slot": 3, "hex": "#EEDDCC", "td_mm": 0.2},
                    {"slot": 1, "hex": "#101010", "td_mm": 0},
                    {"slot": 2, "hex": "#EEDDCC", "td_mm": 10},
                ],
                "samples": [
                    sample("A03", [3], [1], "#DDBBAA"),
                    sample("A01", [1], [1], "#111111"),
                    sample("A02", [2], [1], "#CCAA99"),
                    sample("A04", [2, 1], [50, 50], "#FFFFFF"),
                ],
            }
        ],
    }


def run(dataset):
    return benchmark(dataset, white_slot=3, black_slot=1)


def test_white_normalizes_linear_light_and_reports_clipped_channels():
    normalized, clipped = benchmark_tools["_white_normalize"](
        np.array([[0.25, 0.5, 0.75]]), (0.5, 0.5, 0.5)
    )

    # The decode and encode exponents cancel here, where both use the power branch.
    expected = 1.055 * (0.25 + 0.055) / (0.5 + 0.055) - 0.055
    assert normalized[0] == pytest.approx([expected, 1.0, 1.0])
    assert clipped == 1


def test_scores_mixed_rows_only_and_uses_physical_slots_for_both_palettes(dataset):
    report = run(dataset)
    view = report["views"][0]
    raw = view["treatments"]["raw"]
    normalized = view["treatments"]["white_normalized"]

    assert view["pure_sample_count"] == 3
    assert view["mixed_sample_count"] == 1
    assert view["white_normalization_clipped_channels"] == 3
    assert raw["camera_anchors"]["sample_count"] == 1
    assert raw["camera_anchors"]["samples"][0]["sample_id"] == "A04"
    assert raw["camera_anchors"]["rmse"] == raw["camera_anchors"]["samples"][0]["rmse"]
    assert raw["scanner"]["strata"]["with_black"]["sample_count"] == 1
    assert raw["scanner"]["strata"]["without_black"]["rmse"] is None

    model = TDSidewallMixingModel(
        [0, 10, 0.2], PredictionSettings(mode="td-experimental")
    )
    for palette, colors in {
        "scanner": ("#101010", "#EEDDCC"),
        "camera_anchors": ("#111111", "#CCAA99"),
    }.items():
        expected = model.predict_recipe(
            [hex_to_lab(color) for color in colors], [0, 1], [0.5, 0.5]
        )
        assert raw[palette]["samples"][0]["prediction_hex"][
            "td_experimental"
        ] == lab_to_hex(expected)

    assert (
        raw["scanner"]["samples"][0]["prediction_hex"]
        == normalized["scanner"]["samples"][0]["prediction_hex"]
    )
    assert (
        raw["camera_anchors"]["samples"][0]["prediction_hex"]
        != normalized["camera_anchors"]["samples"][0]["prediction_hex"]
    )


def test_td_weighting_matches_independent_optical_weights():
    colors = [hex_to_lab("#1459C2"), hex_to_lab("#F3C925")]
    model = TDSidewallMixingModel(
        [0, 0.2],
        PredictionSettings(
            mode="td-experimental", effective_path_mm=0.2, cross_band_fraction=0.5
        ),
    )
    # Transmission is 0 and 0.05, giving a mean of 0.025 at equal shares.
    expected = YuleNielsenMixingModel().predict(colors, [0.50625, 0.49375])
    actual = model.predict_recipe(colors, [0, 1], [0.5, 0.5])
    assert actual == pytest.approx(expected, abs=1e-10)
    baseline = YuleNielsenMixingModel().predict(colors, [0.5, 0.5])
    assert actual != pytest.approx(baseline, abs=1e-6)


def test_unknown_td_falls_back_and_zero_share_does_not_enter_black_stratum(dataset):
    dataset["views"][0]["filaments"][2]["td_mm"] = None
    dataset["views"][0]["samples"].append(
        sample("A05", [1, 2, 3], [0, 2, 5], "#DDBBAA")
    )

    raw = run(dataset)["views"][0]["treatments"]["raw"]["scanner"]
    first, second = raw["samples"]

    assert first["td_source"] == "color-only-missing-td"
    assert (
        first["prediction_hex"]["td_experimental"]
        == first["prediction_hex"]["yule_nielsen_n3"]
    )
    assert second["physical_slots"] == [2, 3]
    assert second["td_source"] == "color-only-missing-td"
    assert raw["strata"]["without_black"]["sample_count"] == 1
    assert raw["td_vs_n3"]["tied"] == 2
    model = "yule_nielsen_n3"
    first_rmse, second_rmse = first["rmse"][model], second["rmse"][model]
    assert raw["rmse"][model] == pytest.approx(
        math.sqrt((first_rmse**2 + second_rmse**2) / 2)
    )


def test_aggregates_repeated_photos_within_plate_then_weights_plates_equally(dataset):
    first = dataset["views"][0]
    repeat = copy.deepcopy(first)
    repeat["id"] = "plate-a-second"
    repeat["samples"][-1].update(
        camera_hex="#AAAAAA", physical_slots=[1, 2, 3], ratios=[1, 1, 0]
    )
    other = copy.deepcopy(first)
    other.update(id="plate-b-front", plate="B")
    for row in other["samples"]:
        row["sample_id"] = "B" + row["sample_id"][1:]
    other["samples"][-1]["camera_hex"] = "#212121"
    dataset["views"].extend([repeat, other])

    report = run(dataset)
    aggregate = report["aggregate"]["raw"]["scanner"]
    scores = [
        view["treatments"]["raw"]["scanner"]["rmse"]["linear_n1"]
        for view in report["views"]
    ]

    assert report["unique_mixed_sample_count"] == 2
    assert aggregate["plate_count"] == 2
    assert aggregate["plates"]["A"]["view_count"] == 2
    assert aggregate["mean_plate_rmse"]["linear_n1"] == pytest.approx(
        ((scores[0] + scores[1]) / 2 + scores[2]) / 2
    )


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda view: view.update(plate="D"), "development plate"),
        (
            lambda view: view["samples"][1].update(sample_id="A03"),
            "duplicate sample IDs",
        ),
        (
            lambda view: view["samples"][-1].update(physical_slots=[1, 1]),
            "duplicate physical slots",
        ),
        (lambda view: view["samples"][-1].update(ratios=[0, 0]), "positive total"),
        (lambda view: view["filaments"][0].update(slot=1), "filament slots"),
        (
            lambda view: view["filaments"][0].update(td_mm=math.inf),
            "td_mm must be finite",
        ),
        (
            lambda view: view["samples"][-1].update(ratios=[math.nan, 1]),
            "ratio must be finite",
        ),
        (lambda view: view["samples"].pop(0), "exactly one pure sample"),
        (
            lambda view: view["samples"].append(sample("A05", [3], [1], "#FFDDCC")),
            "exactly one pure sample",
        ),
        (lambda view: view["samples"][0].update(camera_hex="#00FFFF"), "white anchor"),
    ],
)
def test_rejects_invalid_views(dataset, change, message):
    change(dataset["views"][0])

    with pytest.raises(ValueError, match=message):
        run(dataset)


def test_rejects_inconsistent_recipe_for_repeated_sample(dataset):
    repeat = copy.deepcopy(dataset["views"][0])
    repeat["id"] = "plate-a-second"
    repeat["samples"][-1]["ratios"] = [5, 15]
    dataset["views"].append(repeat)

    with pytest.raises(ValueError, match="inconsistent recipes"):
        run(dataset)


def test_rejects_duplicate_view_id_and_invalid_black_slot(dataset):
    with pytest.raises(ValueError, match="distinct from white_slot"):
        benchmark(dataset, white_slot=3, black_slot=3)
    with pytest.raises(ValueError, match="missing black slot"):
        benchmark(dataset, white_slot=3, black_slot=4)
    dataset["views"].append(copy.deepcopy(dataset["views"][0]))

    with pytest.raises(ValueError, match="duplicate view IDs"):
        run(dataset)


@pytest.mark.parametrize(
    "change, message",
    [
        (
            lambda view: view["samples"][0].update(sample_id="X03"),
            "inconsistent sample IDs",
        ),
        (
            lambda view: view["filaments"][0].update(td_mm=None),
            "inconsistent scanner palette",
        ),
        (
            lambda view: view["filaments"][0].update(hex="#EEEEEE"),
            "inconsistent scanner palette",
        ),
    ],
)
def test_rejects_views_of_same_plate_with_different_samples_or_palette(
    dataset, change, message
):
    repeat = copy.deepcopy(dataset["views"][0])
    repeat["id"] = "plate-a-second"
    change(repeat)
    dataset["views"].append(repeat)

    with pytest.raises(ValueError, match=message):
        run(dataset)


def test_cli_report_identifies_the_dataset_and_source(
    dataset, tmp_path, monkeypatch, capsys
):
    dataset["statistic"] = "channel_median"
    dataset["views"][0]["source_sha256"] = sha256(b"photo").hexdigest()
    input_path = tmp_path / "camera.json"
    output_path = tmp_path / "comparison.json"
    contents = json.dumps(dataset).encode()
    input_path.write_bytes(contents)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(BENCHMARK_PATH),
            str(input_path),
            "--output",
            str(output_path),
            "--white-slot",
            "3",
            "--black-slot",
            "1",
        ],
    )

    benchmark_tools["main"]()

    report = json.loads(output_path.read_bytes())
    assert report["input_sha256"] == sha256(contents).hexdigest()
    assert report["statistic"] == "channel_median"
    assert report["views"][0]["source_sha256"] == sha256(b"photo").hexdigest()
    assert "Mean of plates" in capsys.readouterr().out


@pytest.mark.parametrize("alias", ["same path", "symlink", "hard link"])
def test_cli_preserves_input_when_output_aliases_it(
    dataset, tmp_path, monkeypatch, capsys, alias
):
    input_path = tmp_path / "camera.json"
    output_path = tmp_path / "comparison.json"
    contents = json.dumps(dataset).encode()
    input_path.write_bytes(contents)
    if alias == "same path":
        output_path = input_path
    elif alias == "symlink":
        output_path.symlink_to(input_path)
    else:
        output_path.hardlink_to(input_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(BENCHMARK_PATH),
            str(input_path),
            "--output",
            str(output_path),
            "--white-slot",
            "3",
            "--black-slot",
            "1",
        ],
    )

    with pytest.raises(SystemExit) as error:
        benchmark_tools["main"]()

    assert error.value.code == 2
    assert "output must be a different file from input" in capsys.readouterr().err
    assert input_path.read_bytes() == contents
