from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app


def test_recipe_preview_matches_applied_solver_and_rejects_multiple_targets(tmp_path):
    body = {"targets": ["#008844"], "filaments": [
        {"name": "Cyan", "hex": "#00AABB"}, {"name": "Yellow", "hex": "#EEEE00"}],
        "overrides": {"#008844": {"indices": [0, 1], "ratios": [0.7, 0.3]}}}
    with TestClient(create_app(tmp_path / "colors.sqlite3", public=True)) as client:
        preview = client.post("/api/recipe-preview", json=body)
        applied = client.post("/api/solve", json=body)
        assert preview.status_code == applied.status_code == 200
        assert preview.json()["recipes"] == applied.json()["recipes"]
        assert client.post("/api/recipe-preview", json={**body, "targets": ["#008844", "#FFFFFF"]}).status_code == 422
    assert not (tmp_path / "colors.sqlite3").exists()
