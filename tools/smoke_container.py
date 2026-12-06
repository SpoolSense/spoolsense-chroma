"""Run with `docker run --rm -i --network none IMAGE python < tools/smoke_container.py`."""

import io
import json
import platform
import resource
from zipfile import ZipFile

from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.reader import read_3mf


def main():
    with TestClient(create_app(public=True)) as http:
        config = http.get("/api/config").json()
        assert config["public"] is True
        assert config["conversion_targets"]["orca"]["available"] is True
        assert http.get("/static/app.js").status_code == 200
        scene = http.get("/api/demo").json()
        original = http.get("/api/demo.3mf").content
        body = {
            "targets": [t["hex"] for t in scene["targets"]],
            "filaments": [
                {"name": f"Slot {i + 1}", "hex": color}
                for i, color in enumerate(
                    [
                        "#0086D6",
                        "#F4EE2A",
                        "#EC008C",
                        "#242628",
                        "#F4F3E9",
                        "#E53935",
                        "#3949AB",
                    ]
                )
            ],
        }
        response = http.post("/api/solve", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["mix_model"] == "yule-nielsen-n3"
        converted = http.post(
            "/api/convert",
            files={"file": ("demo.3mf", original)},
            data={"settings": json.dumps({**body, "slicer": "orca"})},
        )
        assert converted.status_code == 200, converted.text
        assert not read_3mf(converted.content)["warnings"]
        swatches = http.post("/api/swatches", json={**body, "slicer": "orca"})
        assert swatches.status_code == 200, swatches.text
        with ZipFile(io.BytesIO(swatches.content)) as archive:
            key = json.loads(archive.read("color-key.json"))
            assert len(key["tiles"]) == len(body["targets"])
            assert key["mix_model"] == "yule-nielsen-n3"
        print(
            json.dumps(
                {
                    "status": "passed",
                    "architecture": platform.machine(),
                    "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    "targets": len(body["targets"]),
                    "physical_slots": 7,
                    "converted_bytes": len(converted.content),
                }
            )
        )


if __name__ == "__main__":
    main()
