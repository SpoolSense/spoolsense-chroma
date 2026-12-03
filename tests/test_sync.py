import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from spoolsense_chroma import sync
from spoolsense_chroma.colors import Lab
from spoolsense_chroma.storage import ColorStore, FilamentColor

NEXT = "https://filamentcolors.xyz/api/swatch/?page=2&page_size=100"


def swatch(id, name, *, lab=(50.25, -2.1, 4.5)):
    return {
        "id": id,
        "color_name": name,
        "hex_color": "abcdef",
        "manufacturer": {"name": "Example"},
        "td": 2.4,
        "filament_type": {"name": "Starlight", "parent_type": {"name": "PLA"}},
        "lab_l": lab[0],
        "lab_a": lab[1],
        "lab_b": lab[2],
    }


def page(*records, count=None, next=None):
    return httpx.Response(
        200,
        json={
            "count": len(records) if count is None else count,
            "next": next,
            "results": records,
        },
    )


@pytest.fixture
def no_sleep(monkeypatch):
    delays = []
    monkeypatch.setattr(sync.time, "sleep", delays.append)
    return delays


def refresh(path, *responses, force=False):
    requests = []

    def respond(request):
        requests.append(str(request.url))
        return responses[len(requests) - 1]

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        return sync.sync_catalogue(path, force=force, client=client), requests


def test_import_pages_uses_cache_until_expiry(tmp_path, no_sleep):
    db = tmp_path / "data" / "colors.sqlite3"
    assert sync.get_sync_status(db)["state"] == "empty"
    assert not db.exists()
    first = swatch(1, "Sea Blue")
    first["source_extra"] = {"preserved": True}
    status, requests = refresh(
        db,
        page(first, count=2, next=NEXT),
        page(swatch(2, "Cloud", lab=(None, None, None)), count=2),
    )
    assert status["state"] == "ready" and status["count"] == 2
    assert status["last_attempt"] and status["last_success"] and status["error"] is None
    assert requests == ["https://filamentcolors.xyz/api/swatch/?page_size=100", NEXT]
    assert no_sleep == [sync._PAGE_DELAY]
    assert sync.get_sync_status(db) == status
    assert refresh(db) == (status, [])
    with ColorStore(db) as store:
        entries, total = store.search(
            "Blue pla example", brand="example", filament_type="pla"
        )
        assert total == 1
        entry = entries[0]
        assert entry.color == FilamentColor(
            "Example", "Sea Blue", "Starlight", Lab(50.25, -2.1, 4.5), "#ABCDEF"
        )
        assert entry.parent_type == "PLA" and entry.transmission_distance == 2.4
        assert store.search(q="cloud")[0][0].color.lab is None
        assert (
            json.loads(
                store.connection.execute(
                    "SELECT raw_json FROM synced_swatches WHERE source_id='1'"
                ).fetchone()[0]
            )
            == first
        )
        assert store.search(limit=1, offset=1) == ([entry], 2)
        assert store.search(limit=1, offset=2) == ([], 2)
        store.connection.execute(
            "UPDATE catalogue_sync SET last_success=?",
            ((datetime.now(UTC) - timedelta(hours=25)).isoformat(),),
        )
        store.connection.commit()
    assert sync.get_sync_status(db)["state"] == "stale"
    renewed, requests = refresh(db, page(swatch(1, "Revised")))
    assert renewed["count"] == len(requests) == 1


def test_source_snapshot_and_manual_override_lifetimes(tmp_path):
    db = tmp_path / "db"
    refresh(db, page(swatch(1, "Original"), swatch(2, "Gone")))
    manual = FilamentColor("My brand", "My measurement", "ABS", None, "234567")
    with ColorStore(db) as store:
        store.save_manual(manual)
        override = store.save_manual(manual, source_id="2")
    status, _ = refresh(db, page(swatch(1, "Revised")), force=True)
    assert status["count"] == 1
    with ColorStore(db) as store:
        assert {(r.id, r.color.name) for r in store.search()[0]} == {
            ("manual:1", "My measurement"),
            ("source:2", "My measurement"),
            ("source:1", "Revised"),
        }
        assert [r.color.name for r in store.search(include_manual=False)[0]] == [
            "Revised"
        ]
        store.delete_manual(override)
        assert store.search()[1] == 2
    refresh(db, page(swatch(2, "Back")), force=True)
    with ColorStore(db) as store:
        assert [r.color.name for r in store.search(include_manual=False)[0]] == ["Back"]


@pytest.mark.parametrize(
    "second,expected_requests",
    [
        (page(swatch(2, "New", lab=(120, 3, 4)), count=2), 2),
        (page(swatch(1, "Duplicate"), count=2), 2),
        (page(count=2), 2),
        (page(swatch(2, "Moved"), count=3), 2),
        (httpx.Response(503), 4),
        (httpx.Response(200, content=b"{"), 2),
    ],
)
def test_incomplete_or_bad_refresh_preserves_previous_snapshot(
    tmp_path, no_sleep, second, expected_requests
):
    db = tmp_path / "db"
    previous, _ = refresh(db, page(swatch(1, "Old")))
    failed, requests = refresh(
        db,
        page(swatch(1, "Uncommitted"), count=2, next=NEXT),
        second,
        second,
        second,
        force=True,
    )
    assert len(requests) == expected_requests
    assert failed["state"] == "stale" and failed["error"]
    assert failed["count"] == 1 and failed["last_success"] == previous["last_success"]
    assert refresh(db) == (failed, [])
    with ColorStore(db) as store:
        assert store.entries()[0].color.name == "Old"


@pytest.mark.parametrize(
    "link",
    [
        "https://other.example/api/swatch/?page=2",
        "http://filamentcolors.xyz/api/swatch/?page=2",
        "https://filamentcolors.xyz/elsewhere/?page=2",
        "https://filamentcolors.xyz/api/swatch/?page_size=100",
    ],
)
def test_rejects_invalid_next_or_repeated_link(tmp_path, no_sleep, link):
    failed, requests = refresh(
        tmp_path / "db", page(swatch(1, "A"), count=2, next=link)
    )
    assert len(requests) == 1
    assert failed["state"] == "error" and failed["count"] == 0
    assert "pagination" in failed["error"]


def test_rate_limit_is_respected_and_retries_are_bounded(tmp_path, no_sleep):
    db = tmp_path / "db"
    status, _ = refresh(
        db,
        httpx.Response(429, headers={"Retry-After": "4"}),
        httpx.Response(502),
        page(swatch(1, "A")),
    )
    assert status["state"] == "ready" and no_sleep == [4, 2]
    failed, requests = refresh(
        db, httpx.Response(429, headers={"Retry-After": "600"}), force=True
    )
    assert len(requests) == 1 and failed["state"] == "stale" and no_sleep == [4, 2]


def test_only_lease_owner_can_sync_and_reader_sees_previous_snapshot(
    tmp_path, no_sleep
):
    db = tmp_path / "db"
    refresh(db, page(swatch(1, "Original")))

    def overlap(request):
        if str(request.url) != NEXT:
            return page(swatch(1, "New"), count=2, next=NEXT)
        assert sync.get_sync_status(db)["state"] == "syncing"
        status, requests = refresh(db, force=True)
        assert status["state"] == "syncing" and not requests
        with ColorStore(db) as other:
            assert [e.color.name for e in other.entries()] == ["Original"]
            other.save_manual(
                FilamentColor("Private", "Concurrent", "PLA", None, "AAAAAA")
            )
        return page(swatch(2, "Newer"), count=2)

    with httpx.Client(transport=httpx.MockTransport(overlap)) as client:
        assert sync.sync_catalogue(db, force=True, client=client)["count"] == 2
    with ColorStore(db) as other:
        assert {e.color.name for e in other.entries()} == {"New", "Newer", "Concurrent"}


def test_expired_lease_can_be_reclaimed(tmp_path):
    db = tmp_path / "db"
    with ColorStore(db) as store:
        store.connection.execute(
            "UPDATE catalogue_sync SET owner='abandoned', lease_until=?",
            ((datetime.now(UTC) - timedelta(hours=1)).isoformat(),),
        )
        store.connection.commit()
    assert refresh(db, page(swatch(1, "Recovered")))[0]["state"] == "ready"


def test_page_byte_limit_and_redirects(tmp_path, monkeypatch):
    db = tmp_path / "db"
    monkeypatch.setattr(sync, "_MAX_PAGE_BYTES", 16)
    failed, _ = refresh(db, page(swatch(1, "Oversized")))
    assert "byte limit" in failed["error"]
    failed, requests = refresh(
        db,
        httpx.Response(302, headers={"Location": "https://other.example/"}),
        force=True,
    )
    assert "HTTP 302" in failed["error"] and len(requests) == 1
