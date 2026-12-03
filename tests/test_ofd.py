import gzip
import json

import httpx
import pytest

from spoolsense_chroma import sync
from spoolsense_chroma.storage import ColorStore, FilamentColor


def snapshot():
    return {
        "brands": [{"id": "brand", "name": "Example"}],
        "filaments": [
            {"id": "line", "brand_id": "brand", "name": "PLA Plus", "material": "PLA"}
        ],
        "variants": [
            {
                "uuid": "cyan",
                "name": "Cyan",
                "filament_id": "line",
                "color_hex": "#008AFF",
                "transmission_distance": 2.5,
            }
        ],
    }


def refresh(path, data):
    payload = gzip.compress(json.dumps(data).encode())

    def respond(request):
        assert (
            str(request.url) == "https://api.openfilamentdatabase.org/json/all.json.gz"
        )
        return httpx.Response(200, content=payload)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        return sync.sync_catalogue(path, client=client, force=True, source="ofd")


def test_source_isolation_and_single_color_normalization(tmp_path):
    path = tmp_path / "colors.sqlite"
    with ColorStore(path) as original:
        original.upsert_synced(
            "cyan", FilamentColor("Other", "Blue", "PETG", None, "005588"), {}
        )
        original.save_manual(FilamentColor("Private", "Purple", "PLA", None, "882288"))
    data = snapshot()
    cyan = data["variants"][0]
    for extra in (
        {"color_hexes": ["#000000", "#FFFFFF"]},
        {"traits": {"gradual_color_change": True}},
        {"traits": {"coextruded": True}},
        {"name": "Dual-Color"},
    ):
        data["variants"].append(cyan | extra)
    status = refresh(path, data)
    assert status["state"] == "ready" and status["count"] == 1
    assert sync.get_sync_status(path, "ofd") == status
    with ColorStore(sync.catalogue_path(path, "ofd")) as ofd:
        [entry] = ofd.entries()
        assert entry.color == FilamentColor(
            "Example", "PLA Plus Cyan", "PLA", None, "#008AFF"
        )
        assert entry.transmission_distance == 2.5 and entry.source_id == "cyan"
    with ColorStore(path) as original:
        assert {e.color.name for e in original.entries()} == {"Blue", "Purple"}


def test_malformed_ofd_snapshot_preserves_previous_cache(tmp_path, monkeypatch):
    path = tmp_path / "db"
    previous = refresh(path, snapshot())
    broken = snapshot()
    broken["variants"][0]["filament_id"] = "gone"
    failed = refresh(path, broken)
    assert failed["state"] == "stale" and failed["count"] == 1
    assert failed["last_success"] == previous["last_success"]
    monkeypatch.setattr(sync, "_OFD_DECODED_LIMIT", 8)
    assert "byte limit" in refresh(path, snapshot())["error"]
    with pytest.raises(ValueError, match="Unknown catalogue"):
        sync.get_sync_status(path, "../other")
