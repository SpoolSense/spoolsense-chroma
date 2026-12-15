import io
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app


def test_simulated_palette_stays_marked_in_export_and_cannot_enter_catalogue(tmp_path):
    filament = {"name": "Simulation fixture", "hex": "#123456", "simulated": True}
    with TestClient(create_app(tmp_path / "colors.sqlite3"), base_url="http://localhost") as client:
        denied = client.post("/api/filaments", json=filament)
        assert denied.status_code == 422
        assert "Simulated readings" in denied.json()["detail"]
        settings = {"targets": ["#123456"], "filaments": [filament], "slicer": "orca"}
        solve = client.post("/api/solve", json={k: v for k, v in settings.items() if k != "slicer"})
        assert solve.status_code == 200
        assert any("Simulation data" in warning for warning in solve.json()["warnings"])
        exported = client.post("/api/swatches", json=settings)
        assert exported.status_code == 200, exported.text
        with ZipFile(io.BytesIO(exported.content)) as archive:
            key = json.loads(archive.read("color-key.json"))
        assert key["filaments"][0]["simulated"] is True
        assert client.get("/api/filaments", params={"q": "Simulation fixture"}).json()["entries"] == []
