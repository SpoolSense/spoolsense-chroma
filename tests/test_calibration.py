import json
from copy import deepcopy
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from spoolsense_chroma.calibration import ReferenceInput, reference_check
from spoolsense_chroma.scanner import MAX_SAMPLES, Sample, ScannerDevice, _aggregate


def captured(values, *, simulated=False):
    device = ScannerDevice("test-unit", "Test device", simulated)
    return _aggregate(
        device,
        [
            Sample(
                color,
                td_mm,
                datetime(2026, 1, 1, 0, 0, i, tzinfo=UTC).isoformat(),
                "sample frame",
            )
            for i, (color, td_mm) in enumerate(values)
        ],
    )


def test_report_contains_observed_medians_retains_spans_and_has_no_side_effects():
    result = captured([("#102010", 1.0), ("#142210", 1.05), ("#122017", 1.1)])
    original = deepcopy(result)
    report = reference_check(
        result,
        reference_hex="122010",
        reference_td_mm=2.0,
        reference_label="  Reference A  ",
    )
    assert result == original
    assert report["schema_version"] == 1
    assert report["device"] == "test-unit"
    assert report["simulated"] is False
    assert report["observed"] == {
        "hex": "#122010",
        "td_mm": 1.05,
        "sample_count": 3,
        "stability": "unstable",
    }
    assert report["reference"] == {
        "hex": "#122010",
        "td_mm": 2.0,
        "label": "Reference A",
    }
    comparison = report["comparison"]
    assert comparison == pytest.approx(
        {
            "delta_e_2000": 0.0,
            "td_difference_mm": -0.95,
            "td_difference_percent": -47.5,
            "lab_provenance": "derived",
        }
    )
    assert report["repeatability"] == pytest.approx(
        {
            "td_min_mm": 1.0,
            "td_max_mm": 1.1,
            "td_span_mm": 0.1,
            "rgb_max_channel_span": 7,
        }
    )
    assert [s["hex"] for s in report["samples"]] == ["#102010", "#142210", "#122017"]
    assert [s["td_mm"] for s in report["samples"]] == [1, 1.05, 1.1]
    for sample, raw in zip(
        report["samples"], result["raw_data"]["samples"], strict=True
    ):
        assert datetime.fromisoformat(sample["measured_at"]) == datetime.fromisoformat(
            raw["measured_at"]
        )
        assert "raw" not in sample
    assert report["warnings"] and report["measured_at"] == result["measured_at"]
    json.dumps(report, allow_nan=False)


def test_color_comparison_uses_hex_derived_lab_only():
    result = captured([("#000000", 1.0)] * 3)
    result.update(lab=(100, 0, 0), lab_provenance="measured")
    report = reference_check(result, reference_hex="ffffff")
    assert report["comparison"] == {
        "delta_e_2000": pytest.approx(100.0, abs=1e-5),
        "lab_provenance": "derived",
        "td_difference_mm": None,
        "td_difference_percent": None,
    }
    assert any("measurement accuracy" in warning for warning in report["warnings"])
    assert any("derived from sRGB hex" in warning for warning in report["warnings"])


@pytest.mark.parametrize(
    ("reference", "diff", "percent"),
    [(None, None, None), (0, 1, None), (2, -1, -50), (0.5, 0.5, 100)],
)
def test_td_only_and_optional_reference(reference, diff, percent):
    report = reference_check(
        captured([("#102030", 1.0)], simulated=True), reference_td_mm=reference
    )
    assert report["observed"]["stability"] == "unknown"
    assert report["reference"]["td_mm"] == reference
    assert report["comparison"] == {
        "delta_e_2000": None,
        "lab_provenance": None,
        "td_difference_mm": diff,
        "td_difference_percent": percent,
    }
    assert report["simulated"] is True and any(
        "Simulated" in warning for warning in report["warnings"]
    )
    assert any("zero reference" in warning for warning in report["warnings"]) == (
        reference == 0
    )


def test_near_zero_reference_cannot_produce_infinite_json():
    report = reference_check(captured([("#102030", 1.0)]), reference_td_mm=1e-320)
    assert report["comparison"]["td_difference_mm"] == 1.0
    assert report["comparison"]["td_difference_percent"] is None
    assert any("numeric range" in warning for warning in report["warnings"])
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"reference_hex": "#07"},
        {"reference_hex": "#123456ff"},
        {"reference_td_mm": True},
        {"reference_td_mm": "1.2"},
        {"reference_td_mm": -1},
        {"reference_td_mm": float("inf")},
        {"reference_td_mm": float("nan")},
        {"reference_td_mm": 10001},
        {"reference_label": "x" * 161},
        {"unknown_field": "value"},
    ],
)
def test_invalid_reference_is_rejected(kwargs):
    with pytest.raises(ValidationError):
        ReferenceInput(**kwargs)


@pytest.mark.parametrize(
    "update",
    [
        {"sample_type": "printed_sample"},
        {"td_mm": False},
        {"sample_count": 1},
        {"raw_data": {"simulated": True}},
        {"raw_data": {"simulated": "yes", "samples": []}},
    ],
)
def test_incomplete_or_wrong_sample_type_rejected(update):
    result = captured([("#102030", 1.0)] * 3)
    with pytest.raises(ValueError):
        reference_check(result | update)


@pytest.mark.parametrize(
    "update",
    [
        {"hex": "#12345678"},
        {"td_mm": float("nan")},
        {"td_mm": False},
        {"td_mm": 10001},
        {"measured_at": "yesterday"},
    ],
)
def test_malformed_retained_sample_rejected(update):
    result = captured([("#112233", 1)] * 3)
    result["raw_data"]["samples"][0].update(update)
    with pytest.raises(ValueError):
        reference_check(result)


def test_too_many_retained_samples_rejected():
    result = captured([("#112233", 1)] * (MAX_SAMPLES + 1))
    with pytest.raises(ValueError):
        reference_check(result)
