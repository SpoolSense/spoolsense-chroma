import json

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma import writer
from spoolsense_chroma.app import create_app
from spoolsense_chroma.writer import conversion_profile_available


def client(tmp_path, public=False):
    return TestClient(
        create_app(tmp_path / "catalogue.sqlite3", public=public),
        base_url="http://localhost",
    )


def test_demo_upload_and_solve(tmp_path):
    with client(tmp_path) as http:
        demo = http.get("/api/demo")
        assert demo.status_code == 200
        scene = demo.json()
        assert scene["meshes"] and scene["targets"]
        archive = http.get("/api/demo.3mf")
        assert archive.status_code == 200
        uploaded = http.post("/api/preview", content=archive.content)
        assert uploaded.status_code == 200
        assert uploaded.json() == scene
        colors = [target["hex"] for target in scene["targets"]]
        solved = http.post(
            "/api/solve",
            json={
                "targets": colors,
                "filaments": [
                    {"name": "Matching swatch", "hex": colors[0], "material": "PLA"}
                ],
            },
        )
        assert solved.status_code == 200
        assert len(solved.json()["recipes"]) == len(colors)
        assert solved.json()["recipes"][0]["delta_e"] < 1e-8
        assert solved.json()["warnings"]
        assert not (tmp_path / "catalogue.sqlite3").exists()


def test_manual_catalogue_persists_but_public_mode_is_isolated(tmp_path):
    with client(tmp_path) as http:
        response = http.post(
            "/api/filaments",
            json={
                "name": "Measured grey",
                "manufacturer": "Example",
                "material": "PLA",
                "hex": "808080",
                "lab": [52, 0, 0],
            },
        )
        assert response.status_code == 201
    with client(tmp_path) as http:
        entries = http.get("/api/filaments?q=MEASURED").json()["entries"]
        assert len(entries) == 1
        assert entries[0]["hex"] == "#808080"
        assert entries[0]["lab"] == [52, 0, 0]
        assert http.get("/api/filaments?q=missing").json()["entries"] == []
    with client(tmp_path, public=True) as http:
        assert http.get("/api/filaments").json()["entries"] == []
        assert (
            http.post(
                "/api/filaments", json={"name": "Other", "hex": "000000"}
            ).status_code
            == 403
        )
        assert http.get("/api/config").json()["persistent_catalogue"] is False


def test_bad_upload_and_request_limits(tmp_path):
    with client(tmp_path) as http:
        assert http.get("/", headers={"Host": "example.invalid"}).status_code == 400
        assert http.post("/api/preview", content=b"not a zip").status_code == 400
        assert http.post("/api/preview", content=b"").status_code == 400
        assert (
            http.post("/api/solve", content=b"x" * (256 * 1024 + 1)).status_code == 413
        )
        assert (
            http.post(
                "/api/filaments", headers={"Origin": "https://example.invalid"}
            ).status_code
            == 403
        )
        assert (
            http.post(
                "/api/solve",
                json={
                    "targets": ["#ABCDEF"],
                    "filaments": [
                        {"name": "Invalid", "hex": "#ABCDEF", "lab": [101, 0, 0]}
                    ],
                },
            ).status_code
            == 422
        )
        assert (
            http.post(
                "/api/solve",
                json={
                    "targets": ["#ABCDEF"],
                    "step_percent": 1,
                    "filaments": [{"name": "Example", "hex": "#ABCDEF"}],
                },
            ).status_code
            == 422
        )


def test_static_app(tmp_path):
    with client(tmp_path) as http:
        response = http.get("/")
        assert response.status_code == 200
        assert "SpoolSense" in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert http.get("/static/app.js").status_code == 200


def test_mixed_material_warning(tmp_path):
    with client(tmp_path) as http:
        response = http.post(
            "/api/solve",
            json={
                "targets": ["#808080"],
                "filaments": [
                    {"name": "White", "hex": "#FFFFFF", "material": "PLA"},
                    {"name": "Black", "hex": "#000000", "material": "PETG"},
                ],
            },
        )
        assert response.status_code == 200
        assert any("Mixed materials" in text for text in response.json()["warnings"])


def test_conversion_rejects_stale_target_colors(tmp_path):
    with client(tmp_path) as http:
        source = http.get("/api/demo.3mf").content
        response = http.post(
            "/api/convert",
            files={"file": ("demo.3mf", source, "model/3mf")},
            data={
                "settings": json.dumps(
                    {
                        "targets": ["#000000"],
                        "filaments": [{"name": "Black", "hex": "#000000"}],
                    }
                )
            },
        )
        assert response.status_code == 400
        assert "Preview the file again" in response.json()["detail"]


def test_conversion_targets_report_independent_availability(tmp_path, monkeypatch):
    monkeypatch.setattr(
        writer, "conversion_profile_available", lambda *, target: target == "orca"
    )
    with client(tmp_path, public=True) as http:
        config = http.get("/api/config").json()
        assert config["conversion_targets"]["bambu"]["available"] is False
        assert config["conversion_targets"]["orca"]["available"] is True
        assert config["conversion_targets"]["orca"]["name"] == "OrcaSlicer"
        assert config["conversion_targets"]["orca"]["portable"] is True
        assert config["conversion_targets"]["bambu"]["portable"] is False
        assert config["default_conversion_target"] == "orca"


@pytest.mark.parametrize(
    ("slicer", "status", "export_target"),
    [(None, 200, "bambu"), ("orca", 200, "orca"), ("unknown", 422, None)],
)
def test_conversion_dispatches_only_supported_slicers(
    tmp_path, monkeypatch, slicer, status, export_target
):
    selected = []

    def convert(*args, scene, target, prediction, mix_model):
        assert prediction["mode"] == "color-only"
        assert mix_model == "yule-nielsen-n3"
        selected.append(target)
        return args[0]

    monkeypatch.setattr(writer, "convert_3mf", convert)
    with client(tmp_path, public=True) as http:
        scene = http.get("/api/demo").json()
        source = http.get("/api/demo.3mf").content
        body = {
            "targets": [target["hex"] for target in scene["targets"]],
            "filaments": [{"name": "Black", "hex": "#000000"}],
        }
        if slicer is not None:
            body["slicer"] = slicer
            assert http.post("/api/solve", json=body).status_code == 422
        response = http.post(
            "/api/convert",
            files={"file": ("demo.3mf", source, "model/3mf")},
            data={"settings": json.dumps(body)},
        )
        assert response.status_code == status
        assert selected == ([export_target] if export_target else [])
        if export_target:
            assert response.content == source
            assert (
                response.headers["content-disposition"]
                == 'attachment; filename="demo-ss_chroma.3mf"'
            )


def test_preview_limit_is_enforced_even_without_content_length(tmp_path, monkeypatch):
    monkeypatch.setattr("spoolsense_chroma.app.MAX_UPLOAD", 16)
    with client(tmp_path) as http:
        response = http.post("/api/preview", content=iter([b"a" * 10, b"b" * 10]))
        assert response.status_code == 413


def test_missing_export_profiles_leave_preview_available(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMA_BAMBU_PROFILES", str(tmp_path / "missing-profiles"))
    with client(tmp_path) as http:
        assert http.get("/api/config").json()["conversion_available"] is False
        assert http.get("/api/demo").status_code == 200


@pytest.mark.skipif(
    not conversion_profile_available(), reason="Stock Bambu P3C profiles not installed"
)
def test_demo_conversion_download_round_trip(tmp_path):
    with client(tmp_path, public=True) as http:
        scene = http.get("/api/demo").json()
        source = http.get("/api/demo.3mf").content
        body = {
            "targets": [target["hex"] for target in scene["targets"]],
            "filaments": [
                {"name": "Black", "hex": "#000000"},
                {"name": "White", "hex": "#FFFFFF"},
            ],
        }
        solved = http.post("/api/solve", json=body).json()
        converted = http.post(
            "/api/convert",
            files={"file": ("demo.3mf", source, "model/3mf")},
            data={"settings": json.dumps(body)},
        )
        assert converted.status_code == 200
        assert "attachment" in converted.headers["content-disposition"]
        preview = http.post("/api/preview", content=converted.content)
        assert preview.status_code == 200
        result = preview.json()
        assert {target["hex"] for target in result["targets"]} == {
            recipe["predicted_hex"] for recipe in solved["recipes"]
        }
        assert sum(t["triangle_count"] for t in result["targets"]) == sum(
            t["triangle_count"] for t in scene["targets"]
        )
        assert not (tmp_path / "catalogue.sqlite3").exists()
