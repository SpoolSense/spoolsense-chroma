from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_calibration import captured
from test_scanner_api import FakeScanner

from spoolsense_chroma.app import create_app
from spoolsense_chroma.device_calibration import (
    DeviceCalibrationInput,
    DeviceCalibrationStore,
    apply_profile,
    build_profile,
)
from spoolsense_chroma.measurements import Measurement


def inputs(**overrides):
    return {
        "name": "Reference fixture",
        "device_id": "test-device",
        "device_setup": "Fixture firmware and optical setup",
        "reference_source": "Independent fixture measurements",
        "color": True,
        "td": True,
        "samples": [
            {
                "label": label,
                "role": role,
                "observed_hex": color,
                "observed_td_mm": td,
                "reference_hex": color,
                "reference_td_mm": td * 2,
            }
            for label, role, color, td in [
                ("dark", "fit", "#000000", 0.0),
                ("middle", "fit", "#808080", 2.0),
                ("light", "fit", "#FFFFFF", 4.0),
                ("held out", "validation", "#456789", 3.0),
            ]
        ],
        **overrides,
    }


def test_fit_validation_and_immutable_provenance(tmp_path):
    profile = build_profile(DeviceCalibrationInput(**inputs()), simulated=False)
    assert profile["eligible"]
    assert profile["evaluation"][-1]["before_td_error_mm"] == 3
    assert profile["evaluation"][-1]["after_td_error_mm"] == 0
    result = captured([("#456789", 3.0)] * 3)
    result["device"] = "test-device"
    original = deepcopy(result)
    corrected = apply_profile(result, profile)
    assert result == original
    assert corrected["td_mm"] == 6
    assert corrected["hex"] == result["hex"]
    assert corrected["raw_data"]["samples"] == result["raw_data"]["samples"]
    assert corrected["raw_data"]["device_reported"]["td_mm"] == 3
    assert corrected["raw_data"]["device_calibration"] == profile
    record = Measurement.model_validate(
        {**corrected, "scope": "spool", "scope_id": "local:fixture"}
    )
    from spoolsense_chroma.measurement_sync import _values

    assert _values(record)["chroma_source"].endswith(
        ";chroma-calibration:" + profile["id"]
    )
    with pytest.raises(ValueError, match="already"):
        apply_profile(corrected, profile)
    store = DeviceCalibrationStore(tmp_path / "data.sqlite3")
    assert store.list() == [] and not store.path.exists()
    store.save(profile)
    store.save(profile)
    assert DeviceCalibrationStore(tmp_path / "data.sqlite3").list() == [profile]


@pytest.mark.parametrize("change", ["device", "simulation", "range"])
def test_wrong_device_simulation_and_extrapolation_are_rejected(change):
    profile = build_profile(DeviceCalibrationInput(**inputs()), simulated=False)
    result = captured([("#456789", 3.0)] * 3)
    result["device"] = "test-device"
    if change == "device":
        result["device"] = "other-device"
    if change == "simulation":
        result["raw_data"]["simulated"] = True
    if change == "range":
        result["td_mm"] = 5
    with pytest.raises(ValueError):
        apply_profile(result, profile)


def test_color_fit_corrects_a_known_gain_on_an_independent_sample():
    from colour.models import eotf_inverse_sRGB, eotf_sRGB

    from spoolsense_chroma.colors import hex_to_srgb, srgb_to_hex

    body = inputs(td=False)
    for row in body["samples"]:
        row["reference_hex"] = srgb_to_hex(
            eotf_inverse_sRGB(eotf_sRGB(hex_to_srgb(row["observed_hex"])) * 0.8)
        )
    profile = build_profile(DeviceCalibrationInput(**body), simulated=False)
    held = profile["evaluation"][-1]
    assert profile["eligible"] and held["after_delta_e"] < held["before_delta_e"]
    assert held["after_delta_e"] < 0.5


def test_bad_reference_coverage_and_missing_validation_are_rejected():
    body = inputs()
    for row in body["samples"]:
        row["observed_hex"] = "#808080"
    with pytest.raises(ValueError, match="wider range"):
        build_profile(DeviceCalibrationInput(**body), simulated=False)
    body = inputs()
    body["samples"][-1]["role"] = "fit"
    with pytest.raises(ValueError, match="validation"):
        DeviceCalibrationInput(**body)
    body = inputs()
    body["samples"][0]["observed_td_mm"] = float("nan")
    with pytest.raises(ValueError):
        DeviceCalibrationInput(**body)


def test_worse_validation_visible_but_cannot_be_saved(tmp_path):
    body = inputs()
    body["samples"][-1]["reference_td_mm"] = 3
    profile = build_profile(DeviceCalibrationInput(**body), simulated=False)
    assert not profile["eligible"]
    with pytest.raises(ValueError, match="Validation error increased"):
        DeviceCalibrationStore(tmp_path / "data.sqlite3").save(profile)


def test_api_approval_and_persisted_calibrated_measurement(tmp_path):
    scanner = FakeScanner()
    with TestClient(
        create_app(tmp_path / "data.sqlite3", scanner_service=scanner),
        base_url="http://localhost",
    ) as client:
        profile_response = client.post("/api/scanner/calibrations", json=inputs())
        assert profile_response.status_code == 200, profile_response.text
        profile = profile_response.json()
        payload = {
            "device_id": "test-device",
            "scope_id": "local:fixture",
            "calibration_id": profile["id"],
        }
        assert client.post("/api/scanner/captures", json=payload).status_code == 409
        job = client.post(
            "/api/scanner/captures", json={**payload, "calibration_confirmed": True}
        ).json()
        scanner.finish(job["id"])
        scanner.jobs[job["id"]]["result"]["device"] = "test-device"
        path = f"/api/scanner/captures/{job['id']}"
        headers = {"X-Chroma-Scanner-Token": job["token"]}
        view = client.get(path, headers=headers).json()["result"]
        assert view["td_mm"] == 4.8
        saved = client.post(path + "/save", headers=headers)
        assert saved.status_code == 200, saved.text
        assert saved.json()["palette_values"]["td_mm"] == 4.8
        assert (
            saved.json()["measurement"]["raw_data"]["device_reported"]["td_mm"] == 2.4
        )
        assert client.post(path + "/save", headers=headers).json() == saved.json()
        assert client.get(path).status_code == 404
        # A valid stable device reading outside calibration coverage is not saved
        # as if the requested correction had succeeded.
        next_job = client.post(
            "/api/scanner/captures", json={**payload, "calibration_confirmed": True}
        ).json()
        scanner.finish(next_job["id"])
        scanner.jobs[next_job["id"]]["result"].update(device="test-device", td_mm=5)
        next_headers = {"X-Chroma-Scanner-Token": next_job["token"]}
        next_path = f"/api/scanner/captures/{next_job['id']}"
        failed = client.get(next_path, headers=next_headers).json()
        assert failed["result"]["stability"] == "unknown"
        assert "outside" in failed["result"]["raw_data"]["calibration_error"]
        assert client.post(next_path + "/save", headers=next_headers).status_code == 409
    with TestClient(
        create_app(tmp_path / "data.sqlite3", scanner_service=FakeScanner()),
        base_url="http://localhost",
    ) as client:
        assert client.get("/api/scanner/calibrations").json() == [profile]


def test_public_mode_and_wrong_device_cannot_create_profiles(tmp_path):
    with TestClient(create_app(tmp_path / "public.sqlite3", public=True)) as client:
        assert client.get("/api/scanner/calibrations").status_code == 403
        assert (
            client.post("/api/scanner/calibrations", json=inputs()).status_code == 403
        )
    assert not list(tmp_path.iterdir())
    with TestClient(
        create_app(tmp_path / "private.sqlite3", scanner_service=FakeScanner()),
        base_url="http://localhost",
    ) as client:
        assert (
            client.post(
                "/api/scanner/calibrations", json=inputs(device_id="another-device")
            ).status_code
            == 409
        )


def test_reference_check_remains_device_reported_with_a_correction(tmp_path):
    scanner = FakeScanner()
    with TestClient(
        create_app(tmp_path / "data.sqlite3", scanner_service=scanner),
        base_url="http://localhost",
    ) as client:
        profile = client.post("/api/scanner/calibrations", json=inputs()).json()
        job = client.post(
            "/api/scanner/captures",
            json={
                "device_id": "test-device",
                "scope_id": "local:fixture",
                "calibration_id": profile["id"],
                "calibration_confirmed": True,
            },
        ).json()
        scanner.finish(job["id"])
        scanner.jobs[job["id"]]["result"] = {
            **captured([("#456789", 3)] * 3),
            "device": "test-device",
        }
        headers = {"X-Chroma-Scanner-Token": job["token"]}
        path = f"/api/scanner/captures/{job['id']}"
        assert client.get(path, headers=headers).json()["result"]["td_mm"] == 6
        checked = client.post(
            path + "/reference-check", headers=headers, json={"reference_td_mm": 3}
        )
        assert checked.status_code == 200, checked.text
        assert checked.json()["observed"]["td_mm"] == 3
        assert checked.json()["comparison"]["td_difference_mm"] == 0


def test_oversized_unicode_profile_is_rejected_before_storage(tmp_path):
    body = inputs(color=False)
    body["samples"] = [
        {
            "label": chr(0x4E00 + i) * 256,
            "role": "validation" if i == 23 else "fit",
            "observed_hex": "#808080",
            "observed_td_mm": 10.5 if i == 23 else i,
            "reference_td_mm": 21 if i == 23 else i * 2,
        }
        for i in range(24)
    ]
    with TestClient(
        create_app(tmp_path / "data.sqlite3", scanner_service=FakeScanner()),
        base_url="http://localhost",
    ) as client:
        for endpoint in ("/preview", ""):
            response = client.post("/api/scanner/calibrations" + endpoint, json=body)
            assert response.status_code == 400
            assert "32 KiB" in response.json()["detail"]
        assert client.get("/api/scanner/calibrations").json() == []
    assert not list(tmp_path.glob("*.device-calibration.sqlite3"))


def test_combined_capture_provenance_respects_ledger_size_limit():
    profile = build_profile(DeviceCalibrationInput(**inputs()), simulated=False)
    result = captured([("#456789", 3)] * 3)
    result["device"] = "test-device"
    result["raw_data"]["padding"] = "x" * 64000
    Measurement.bound_raw_data(result["raw_data"])
    with pytest.raises(ValueError, match="raw_data exceeds 64 KiB"):
        apply_profile(result, profile)
    assert "device_calibration" not in result["raw_data"]
