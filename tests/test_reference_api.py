from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from test_scanner_api import FakeScanner

from spoolsense_chroma.app import create_app
from spoolsense_chroma.scanner import ScannerService, SimulatedDriver


def finish_capture(client):
    device = client.get("/api/scanner").json()["devices"][0]["id"]
    response = client.post(
        "/api/scanner/captures",
        json={"device_id": device, "scope_id": "local:reference"},
    )
    assert response.status_code == 202
    capture = response.json()
    headers = {"X-Chroma-Scanner-Token": capture["token"]}
    url = f"/api/scanner/captures/{capture['id']}"
    deadline = monotonic() + 2
    while capture["state"] == "running" and monotonic() < deadline:
        sleep(0.01)
        capture = client.get(url, headers=headers).json()
    assert capture["state"] == "complete"
    return url, headers, capture


def test_reference_report_uses_owned_samples_and_does_not_persist(tmp_path):
    path = tmp_path / "db"
    with TestClient(
        create_app(path, scanner_service=ScannerService(SimulatedDriver(interval_s=0))),
        base_url="http://localhost",
    ) as client:
        url, headers, capture = finish_capture(client)
        reference = {
            "reference_hex": capture["result"]["hex"],
            "reference_td_mm": capture["result"]["td_mm"],
            "reference_label": "Independent reference",
        }
        response = client.post(
            url + "/reference-check", headers=headers, json=reference
        )
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["simulated"] and report["scope_id"].startswith("simulated:")
        assert report["observed"]["sample_count"] == len(report["samples"]) == 3
        assert report["comparison"]["delta_e_2000"] == pytest.approx(0)
        assert report["comparison"]["td_difference_mm"] == 0
        assert report["comparison"]["td_difference_percent"] == 0
        assert report["comparison"]["lab_provenance"] == "derived"
        assert "token" not in report
        assert any("accuracy" in warning for warning in report["warnings"])
        assert not path.exists()
        assert client.get(url, headers=headers).json() == capture
        assert client.post(url + "/reference-check", json={}).status_code == 404
        assert (
            client.post(
                url + "/reference-check",
                headers={"X-Chroma-Scanner-Token": "wrong"},
                json={},
            ).status_code
            == 404
        )
        zero = client.post(
            url + "/reference-check", headers=headers, json={"reference_td_mm": 0}
        ).json()
        assert zero["comparison"]["td_difference_percent"] is None
        assert zero["comparison"]["td_difference_mm"] == capture["result"]["td_mm"]
        unspecified = client.post(
            url + "/reference-check", headers=headers, json={}
        ).json()
        assert unspecified["comparison"]["delta_e_2000"] is None
        assert unspecified["comparison"]["td_difference_mm"] is None
        for bad in (
            {"reference_td_mm": -1},
            {"reference_td_mm": True},
            {"reference_hex": "#123"},
            {"samples": []},
        ):
            assert (
                client.post(
                    url + "/reference-check", headers=headers, json=bad
                ).status_code
                == 422
            )
        assert (
            client.post(
                url + "/reference-check",
                headers={**headers, "Content-Type": "application/json"},
                content='{"reference_td_mm":NaN}',
            ).status_code
            == 422
        )
        assert not path.exists()


def test_running_capture_cannot_produce_report_and_unstable_capture_is_explicit(
    tmp_path,
):
    scanner = FakeScanner()
    with TestClient(
        create_app(tmp_path / "db", scanner_service=scanner),
        base_url="http://localhost",
    ) as client:
        capture = client.post(
            "/api/scanner/captures",
            json={"device_id": "test-device", "scope_id": "local:reference"},
        ).json()
        url = f"/api/scanner/captures/{capture['id']}"
        headers = {"X-Chroma-Scanner-Token": capture["token"]}
        assert (
            client.post(url + "/reference-check", headers=headers, json={}).status_code
            == 409
        )
        scanner.finish(capture["id"], stability="unstable")
        result = scanner.jobs[capture["id"]]["result"]
        result["raw_data"]["samples"] = [
            {"hex": color, "td_mm": td, "measured_at": result["measured_at"]}
            for color, td in [("#000000", 2.0), ("#123456", 2.4), ("#FFFFFF", 4.0)]
        ]
        response = client.post(url + "/reference-check", headers=headers, json={})
        assert response.status_code == 200, response.text
        assert response.json()["observed"]["stability"] == "unstable"
        assert response.json()["repeatability"]["rgb_max_channel_span"] == 255
        assert client.post(url + "/save", headers=headers).status_code == 409
        assert not (tmp_path / "db").exists()


def test_public_reference_check_is_disabled(tmp_path):
    with TestClient(
        create_app(tmp_path / "db", public=True), base_url="http://localhost"
    ) as client:
        assert (
            client.post(
                "/api/scanner/captures/anything/reference-check", json={}
            ).status_code
            == 403
        )
        assert not (tmp_path / "db").exists()
