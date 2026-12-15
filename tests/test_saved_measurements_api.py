import sqlite3
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.app import create_app
from spoolsense_chroma.measurements import (
    Measurement,
    MeasurementBundle,
    MeasurementStore,
)
from spoolsense_chroma.storage import ColorStore


def local_client(db):
    return TestClient(create_app(db, public=False), base_url="http://localhost")


def reading(index, label="Blue", *, day=None, **fields):
    return Measurement.model_validate(
        {
            "id": UUID(int=index),
            "scope": "spool",
            "scope_id": f"local:{label}",
            "hex": "#056BCA",
            "lab": (43.0, 5.0, -42.0),
            "lab_provenance": "measured",
            "td_mm": 4.25,
            "source": "biqu-td1s",
            "device": "private-device-id",
            "sample_type": "raw_filament",
            "measured_at": datetime(2026, 12, day or index, tzinfo=UTC),
            "sample_count": 4,
            "stability": "stable",
            "raw_data": {"simulated": False, "samples": ["private-sample"]},
            **fields,
        }
    )


def seed(db, *records):
    with ColorStore(db) as store:
        MeasurementStore(store.connection).import_bundle(
            MeasurementBundle(schema_version=1, measurements=list(records))
        )


def test_latest_eligible_local_measurement_preserves_palette_values(tmp_path):
    db = tmp_path / "colors.sqlite3"
    approved = reading(3, day=2)
    seed(
        db,
        reading(1),
        reading(2, td_mm=1.5),
        approved,
        reading(4, stability="unstable"),
        reading(5, sample_type="printed_sample"),
        reading(6, source="simulated-td1s"),
        reading(7, raw_data={"simulated": True}),
        reading(8, scope_id="simulated:local:Other"),
        reading(9, scope_id="spoolman:private:spool:1", external_spool_id="1"),
        reading(10, scope="batch", scope_id="local:Batch"),
        reading(11, scope_id="Local:Different namespace"),
    )

    with local_client(db) as client:
        response = client.get("/api/saved-measurements")
        assert client.get("/api/config").json()["saved_measurements_available"] is True

    assert response.status_code == 200
    assert response.json() == {
        "entries": [
            {
                "id": str(approved.id),
                "scope_id": "local:Blue",
                "label": "Blue",
                "measured_at": "2026-12-02T00:00:00.000000+00:00",
                "source": "biqu-td1s",
                "sample_type": "raw_filament",
                "td1s_device_values": True,
                "sample_count": 4,
                "palette_values": {
                    "hex": "#056BCA",
                    "lab": [43.0, 5.0, -42.0],
                    "lab_provenance": "measured",
                    "td_mm": 4.25,
                },
            },
        ],
        "total": 1,
        "limit": 25,
        "offset": 0,
    }


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({}, True),
        ({"td_mm": 0.0}, True),
        ({"td_mm": None}, False),
        ({"source": "independent-meter"}, False),
        ({"raw_data": {"device_calibration": {}}}, False),
    ],
)
def test_automatic_prediction_requires_original_paired_td1s_values(tmp_path, fields, expected):
    db = tmp_path / "colors.sqlite3"
    seed(db, reading(1, **fields))
    with local_client(db) as client:
        entry = client.get("/api/saved-measurements").json()["entries"][0]
    assert entry["td1s_device_values"] is expected
    assert "device" not in entry
    assert "raw_data" not in entry


def test_search_and_pagination_use_distinct_exact_labels(tmp_path):
    db = tmp_path / "colors.sqlite3"
    seed(
        db,
        reading(1, "Blå%_1"),
        reading(2, "BlåAA1"),
        reading(3, "blå%_1"),
        reading(4, "Blå%_1", day=3),
    )

    with local_client(db) as client:

        def page(offset):
            return client.get(
                "/api/saved-measurements",
                params={"q": "BLÅ%_", "limit": 1, "offset": offset},
            ).json()

        first = page(0)
        assert first["total"] == 2
        assert [entry["id"] for entry in first["entries"]] == [str(UUID(int=4))]
        second = page(1)
        assert second["total"] == 2
        assert [entry["label"] for entry in second["entries"]] == ["blå%_1"]
        assert page(2) == {"entries": [], "total": 2, "limit": 1, "offset": 2}
        for params in ({"limit": 101}, {"offset": -1}, {"offset": 2**63}):
            assert (
                client.get("/api/saved-measurements", params=params).status_code == 422
            )


def test_same_spool_keeps_latest_reading_of_each_sample_type(tmp_path):
    db = tmp_path / "colors.sqlite3"
    nix = {"sample_type": "printed_sample", "source": "nix-mini3-usb-experimental",
           "td_mm": None, "stability": "unknown"}
    seed(db, reading(1), reading(2, **nix), reading(3), reading(4, **nix))
    with local_client(db) as client:
        first = client.get("/api/saved-measurements?limit=1").json()
        second = client.get("/api/saved-measurements?limit=1&offset=1").json()
        assert first["total"] == second["total"] == 2
        assert first["entries"][0]["id"] == str(UUID(int=4))
        assert first["entries"][0]["sample_type"] == "printed_sample"
        assert second["entries"][0]["id"] == str(UUID(int=3))
        assert second["entries"][0]["sample_type"] == "raw_filament"
        assert client.get("/api/saved-measurements?offset=2").json()["entries"] == []


@pytest.mark.parametrize("existing", [False, True])
def test_empty_ledger_read_does_not_initialize_storage(tmp_path, existing):
    db = tmp_path / "data" / "colors.sqlite3"
    if existing:
        db.parent.mkdir()
        db.touch()

    with local_client(db) as client:
        assert client.get("/api/saved-measurements").json() == {
            "entries": [],
            "total": 0,
            "limit": 25,
            "offset": 0,
        }

    assert db.parent.exists() is existing
    if existing:
        assert db.read_bytes() == b""


def test_public_site_denies_access_without_opening_storage(tmp_path, monkeypatch):
    def unexpected_read(*args, **kwargs):
        pytest.fail("Public request tried to open SQLite")

    db = tmp_path / "colors.sqlite3"
    seed(db, reading(1))
    monkeypatch.setattr(sqlite3, "connect", unexpected_read)
    with TestClient(create_app(db, public=True), base_url="http://localhost") as client:
        assert client.get("/api/saved-measurements").status_code == 403
        assert client.get("/api/config").json()["saved_measurements_available"] is False


def test_malformed_saved_reading_returns_generic_error(tmp_path):
    db = tmp_path / "colors.sqlite3"
    seed(db, reading(1))
    with ColorStore(db) as store, store.connection:
        store.connection.execute(
            "UPDATE measurements SET payload = json_set(payload, '$.hex', 'bad')"
        )
    with local_client(db) as client:
        response = client.get("/api/saved-measurements")

    assert response.status_code == 503
    assert response.json() == {"detail": "Saved measurements are unavailable"}


def test_remove_local_filament_history_keeps_other_types_and_inventory(tmp_path):
    db = tmp_path / "colors.sqlite3"
    printed = {"sample_type": "printed_sample", "source": "nix-mini3-usb-experimental",
               "td_mm": None, "stability": "unknown"}
    seed(db, reading(1), reading(2), reading(3, **printed),
         reading(4, "Other"), reading(5, scope_id="spoolman:server:spool:1"))
    with local_client(db) as client:
        assert client.delete(f"/api/saved-measurements/{UUID(int=1)}").status_code == 409
        response = client.delete(f"/api/saved-measurements/{UUID(int=2)}")
        assert response.status_code == 200
        assert response.json() == {"deleted": 2}
        entries = client.get("/api/saved-measurements").json()["entries"]
        assert {entry["id"] for entry in entries} == {str(UUID(int=3)), str(UUID(int=4))}
        assert client.delete(f"/api/saved-measurements/{UUID(int=5)}").status_code == 404
    with ColorStore(db) as store:
        assert store.connection.execute("SELECT COUNT(*) FROM measurements").fetchone()[0] == 3


def test_remove_local_filament_denies_public_and_cross_origin(tmp_path):
    db = tmp_path / "colors.sqlite3"
    seed(db, reading(1))
    path = f"/api/saved-measurements/{UUID(int=1)}"
    with TestClient(create_app(db, public=True), base_url="http://localhost") as client:
        assert client.delete(path).status_code == 403
    with local_client(db) as client:
        assert client.delete(path, headers={"origin": "https://other.example"}).status_code == 403
        assert len(client.get("/api/saved-measurements").json()["entries"]) == 1


def test_remove_unknown_local_filament_does_not_create_storage(tmp_path):
    db = tmp_path / "missing.sqlite3"
    with local_client(db) as client:
        assert client.delete(f"/api/saved-measurements/{UUID(int=1)}").status_code == 404
    assert not db.exists()


@pytest.mark.parametrize("blocked", [False, True])
def test_remove_local_history_cleans_statuses_atomically(tmp_path, blocked):
    db = tmp_path / "colors.sqlite3"
    seed(db, reading(1), reading(2), reading(3, "Other"))
    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "CREATE TABLE measurement_remote_status ("
            "measurement_id TEXT PRIMARY KEY REFERENCES measurements(id), "
            "status TEXT NOT NULL, message TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO measurement_remote_status VALUES (?, 'error', 'Fixture')",
            [(str(UUID(int=i)),) for i in (1, 2, 3)],
        )
        if blocked:
            connection.execute(
                "CREATE TABLE retained_reference (measurement_id TEXT REFERENCES measurements(id))"
            )
            connection.execute("INSERT INTO retained_reference VALUES (?)", (str(UUID(int=1)),))
    with local_client(db) as client:
        response = client.delete(f"/api/saved-measurements/{UUID(int=2)}")
    assert response.status_code == (503 if blocked else 200)
    with sqlite3.connect(db) as connection:
        expected = {str(UUID(int=i)) for i in ((1, 2, 3) if blocked else (3,))}
        assert {row[0] for row in connection.execute("SELECT id FROM measurements")} == expected
        assert {row[0] for row in connection.execute("SELECT measurement_id FROM measurement_remote_status")} == expected
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_local_details_persist_across_readings_without_changing_measurements(tmp_path):
    db = tmp_path / "colors.sqlite3"
    raw = reading(1)
    printed = reading(2, sample_type="printed_sample", source="nix-mini3-usb-experimental")
    seed(db, raw, printed, reading(3, label="Other"))
    with sqlite3.connect(db) as connection:
        before = connection.execute("SELECT id, payload FROM measurements ORDER BY id").fetchall()
    with local_client(db) as client:
        response = client.patch(f"/api/saved-measurements/{raw.id}/details", json={
            "material": " ASA ", "manufacturer": " Example brand ",
        })
        assert response.status_code == 200
        assert response.json() == {"material": "ASA", "manufacturer": "Example brand"}
    # A new capture and a new application instance keep the spool's descriptive details.
    newer = reading(4)
    seed(db, newer)
    with local_client(db) as client:
        entries = client.get("/api/saved-measurements").json()["entries"]
        blue = [entry for entry in entries if entry["label"] == "Blue"]
        assert len(blue) == 2
        assert all(entry["details"] == response.json() for entry in blue)
        assert "details" not in next(entry for entry in entries if entry["label"] == "Other")
        assert client.patch(f"/api/saved-measurements/{printed.id}/details", json={
            "material": "PETG", "manufacturer": "",
        }).status_code == 200
        assert all(entry["details"] == {"material": "PETG", "manufacturer": ""}
                   for entry in client.get("/api/saved-measurements").json()["entries"]
                   if entry["label"] == "Blue")
    with sqlite3.connect(db) as connection:
        after = connection.execute("SELECT id, payload FROM measurements ORDER BY id").fetchall()
    assert after[:3] == before


@pytest.mark.parametrize("fields", [
    {"material": ""}, {"material": "   "}, {"material": "x" * 61},
    {"material": "PLA", "manufacturer": "x" * 121},
    {"material": "PLA", "hex": "#000000"},
])
def test_local_details_reject_invalid_fields(tmp_path, fields):
    db = tmp_path / "colors.sqlite3"
    record = reading(1)
    seed(db, record)
    with local_client(db) as client:
        assert client.patch(f"/api/saved-measurements/{record.id}/details", json=fields).status_code == 422
        assert "details" not in client.get("/api/saved-measurements").json()["entries"][0]


@pytest.mark.parametrize("fields", [
    {"stability": "unstable"}, {"source": "simulated-td1s"},
    {"scope_id": "spoolman:example:spool:1"}, {"scope": "batch"},
])
def test_local_details_reject_nonlocal_or_ineligible_readings(tmp_path, fields):
    db = tmp_path / "colors.sqlite3"
    record = reading(1, **fields)
    seed(db, record)
    with local_client(db) as client:
        assert client.patch(f"/api/saved-measurements/{record.id}/details", json={"material": "PLA"}).status_code == 404


def test_local_details_public_and_missing_records(tmp_path):
    db = tmp_path / "colors.sqlite3"
    record = reading(1)
    with local_client(db) as client:
        assert client.patch(f"/api/saved-measurements/{record.id}/details", json={"material": "PLA"}).status_code == 404
    seed(db, record)
    with TestClient(create_app(db, public=True), base_url="http://localhost") as client:
        assert client.patch(f"/api/saved-measurements/{record.id}/details", json={"material": "PLA"}).status_code == 403


def test_removal_keeps_details_until_last_sample_type_removed(tmp_path):
    db = tmp_path / "colors.sqlite3"
    raw = reading(1)
    printed = reading(2, sample_type="printed_sample", source="nix-mini3-usb-experimental")
    seed(db, raw, printed)
    with local_client(db) as client:
        assert client.patch(f"/api/saved-measurements/{raw.id}/details", json={"material": "ASA"}).status_code == 200
        assert client.delete(f"/api/saved-measurements/{raw.id}").status_code == 200
        assert client.get("/api/saved-measurements").json()["entries"][0]["details"]["material"] == "ASA"
        assert client.delete(f"/api/saved-measurements/{printed.id}").status_code == 200
    seed(db, reading(3))
    with local_client(db) as client:
        assert "details" not in client.get("/api/saved-measurements").json()["entries"][0]


def test_creation_details_preserve_existing_spool_details(tmp_path):
    db = tmp_path / "colors.sqlite3"
    first = reading(1)
    newer = reading(2)
    seed(db, first, newer)
    original = {"material": "ASA", "manufacturer": "Original brand"}
    replacement = {"material": "PETG", "manufacturer": "Other brand"}
    with local_client(db) as client:
        first_url = f"/api/saved-measurements/{first.id}/details"
        newer_url = f"/api/saved-measurements/{newer.id}/details"
        assert client.patch(first_url + "?overwrite=false", json=original).json() == original
        response = client.patch(newer_url + "?overwrite=false", json=replacement)
        assert response.status_code == 200
        assert response.json() == original
        assert client.get("/api/saved-measurements").json()["entries"][0]["details"] == original
        # Explicit Edit details retains its existing replacement behavior.
        assert client.patch(newer_url, json=replacement).json() == replacement
        assert client.get("/api/saved-measurements").json()["entries"][0]["details"] == replacement
    with sqlite3.connect(db) as connection:
        payloads = connection.execute("SELECT payload FROM measurements ORDER BY id").fetchall()
    assert [Measurement.model_validate_json(row[0]) for row in payloads] == [first, newer]
