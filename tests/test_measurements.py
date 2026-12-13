import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from spoolsense_chroma.colors import hex_to_lab
from spoolsense_chroma.measurements import (
    Measurement,
    MeasurementBundle,
    MeasurementStore,
)
from spoolsense_chroma.storage import ColorStore, FilamentColor


def reading(**overrides):
    return Measurement.model_validate(
        {
            "scope": "spool",
            "scope_id": "local:spool-A",
            "hex": "abcDEF",
            "source": "bench",
            "sample_type": "raw_filament",
            "measured_at": "2026-04-15T08:00:00-05:00",
            **overrides,
        }
    )


def bundle(*readings):
    return MeasurementBundle(schema_version=1, measurements=list(readings))


def test_round_trip_preserves_metadata_and_nullable_values(tmp_path):
    first = reading()
    second = reading(
        hex="#000000",
        lab=(0, 0, 0),
        lab_provenance="derived",
        td_mm=0,
        device="example instrument",
        sample_count=7,
        stability="stable",
        raw_data={"readings": [0, 0.1], "quality": {"method": "median"}},
        external_spool_id="inventory:001",
        external_filament_id="inventory:002",
    )
    with ColorStore(tmp_path / "first.db") as db:
        store = MeasurementStore(db.connection)
        assert store.import_bundle(bundle(first, second)) == 2
        exported = store.export_bundle().model_dump_json()
    with ColorStore(tmp_path / "other.db") as db:
        store = MeasurementStore(db.connection)
        restored = MeasurementBundle.model_validate_json(exported)
        assert store.import_bundle(restored) == 2
        assert store.import_bundle(restored) == 0
        assert store.export_bundle().model_dump_json() == exported
    records = {row["id"]: row for row in json.loads(exported)["measurements"]}
    assert records[str(first.id)]["measured_at"] == "2026-04-15T13:00:00.000000+00:00"
    assert records[str(first.id)]["hex"] == "#ABCDEF"
    assert records[str(first.id)]["td_mm"] is None
    assert records[str(second.id)]["td_mm"] == 0
    assert first.palette_values() == {
        "hex": "#ABCDEF",
        "lab": None,
        "lab_provenance": None,
        "td_mm": None,
    }


def test_conflicting_id_rolls_back_import():
    original = reading(raw_data={"a": 1, "b": 2})
    reordered = reading(id=original.id, raw_data={"b": 2, "a": 1})
    with ColorStore() as db:
        store = MeasurementStore(db.connection)
        store.import_bundle(bundle(original))
        assert store.import_bundle(bundle(reordered)) == 0
        with pytest.raises(ValueError, match="Conflicting content"):
            store.import_bundle(bundle(reading(), reading(id=original.id, td_mm=3)))
        assert store.export_bundle() == bundle(original)


def test_resolution_keeps_specificity_full_records_and_sample_geometry():
    fallback = reading(scope="filament", scope_id="local:filament-A", td_mm=4)
    batch = reading(scope="batch", scope_id="local:batch-A", td_mm=3)
    spool = reading(measured_at="2026-04-15T13:00:00.000010Z")
    unstable = reading(measured_at="2026-04-16T13:00:00Z", stability="unstable")
    printed = reading(sample_type="printed_sample", td_mm=8)
    with ColorStore() as db:
        store = MeasurementStore(db.connection)
        store.import_bundle(
            bundle(fallback, spool, batch, reading(), unstable, printed)
        )
        assert store.resolve(filament_id=fallback.scope_id) == fallback
        assert (
            store.resolve(batch_id=batch.scope_id, filament_id=fallback.scope_id)
            == batch
        )
        selected = store.resolve(spool_id=spool.scope_id, batch_id=batch.scope_id)
        assert selected == spool and selected.td_mm is None
        assert (
            store.resolve(spool_id=spool.scope_id, sample_type="printed_sample")
            == printed
        )
        assert store.resolve(spool_id="other:spool-A") is None
        assert store.resolve(filament_id=spool.scope_id) is None
        assert store.resolve() is None


def test_palette_conversion_retains_measured_lab_and_marks_derived_lab():
    measured = reading(lab=(54, 17, 22), lab_provenance="measured")
    lab = hex_to_lab("#ABCDEF")
    derived = reading(
        lab=tuple(round(channel) for channel in lab), lab_provenance="derived"
    )
    assert measured.palette_values()["lab"] == (54, 17, 22)
    assert derived.palette_values()["lab"] == lab
    assert derived.lab != lab
    assert derived.palette_values()["lab_provenance"] == "derived"


@pytest.mark.parametrize(
    "invalid",
    [
        {"scope": "all"},
        {"scope_id": "17"},
        {"scope_id": ":17"},
        {"hex": "#123"},
        {"lab": (0, 0, 0)},
        {"lab_provenance": "measured"},
        {"lab": (0, 0, 0), "lab_provenance": "derived"},
        {"lab": (101, 0, 0), "lab_provenance": "measured"},
        {"lab": (30, float("inf"), 0), "lab_provenance": "measured"},
        {"td_mm": -0.1},
        {"td_mm": True},
        {"td_mm": float("nan")},
        {"sample_count": 0},
        {"sample_count": True},
        {"stability": "maybe"},
        {"source": " "},
        {"measured_at": "2026-06-01T09:00:00"},
        {"measured_at": 12345},
        {"measured_at": "123456"},
        {"sample_type": "ink"},
        {"raw_data": "a" * 65536},
        {"raw_data": {"td": float("inf")}},
    ],
)
def test_invalid_measurement(invalid):
    with pytest.raises(ValidationError):
        reading(**invalid)


def test_bundle_requires_version_and_portable_id():
    row = reading().model_dump(mode="json", exclude={"id"})
    with pytest.raises(ValidationError, match="stable id"):
        MeasurementBundle.model_validate({"schema_version": 1, "measurements": [row]})
    for version in [None, True, 2, "1"]:
        with pytest.raises(ValidationError):
            MeasurementBundle.model_validate(
                {"schema_version": version, "measurements": []}
            )


def test_atomic_upgrade_from_v1_preserves_manual_and_synced_records(tmp_path):
    path = tmp_path / "catalogue.db"
    with ColorStore(path) as db:
        public = FilamentColor("Example", "Blue", "PLA", None, "#13579B")
        private = FilamentColor("Example", "My blue", "PLA", None, "#13579C")
        db.upsert_synced("blue", public, {"td": 2.1})
        db.save_manual(private, source_id="blue")
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE measurements")
        connection.execute("PRAGMA user_version = 1")
    original = reading()

    def migrate_and_replay(_):
        with ColorStore(path) as db:
            return MeasurementStore(db.connection).import_bundle(bundle(original))

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(migrate_and_replay, range(2))) == [0, 1]
    with ColorStore(path) as db:
        assert db.connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.search(include_manual=False)[0][0].color == public
        assert db.entries()[0].color == private
        db.upsert_synced("blue", public, {"td": 4.2})
        assert MeasurementStore(db.connection).export_bundle() == bundle(original)
