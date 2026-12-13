import json
import sqlite3

import pytest

from spoolsense_chroma.colors import Lab
from spoolsense_chroma.storage import ColorStore, FilamentColor


def color(name="Example", lightness=50):
    return FilamentColor("Example brand", name, "PLA", Lab(lightness, 0, 0), "#777777")


def test_sync_preserves_override_and_raw_payload(tmp_path):
    path = tmp_path / "colors.sqlite3"
    with ColorStore(path) as store:
        store.upsert_synced("example-1", color(), {"version": 1})
        override = store.save_manual(color("Measured", 52), source_id="example-1")
        store.upsert_synced("example-1", color("Updated source", 49), {"version": 2})
        entries = store.entries()
        assert len(entries) == 1
        assert entries[0].origin == "manual"
        assert entries[0].color == color("Measured", 52)
        assert entries[0].source_id == "example-1"
        assert entries[0].id == "source:example-1"
        assert entries[0].last_synced is not None
        row = store.connection.execute("SELECT * FROM synced_swatches").fetchone()
        assert json.loads(row["raw_json"]) == {"version": 2}
        assert row["name"] == "Updated source"

    with ColorStore(path) as store:
        assert store.entries()[0].color.name == "Measured"
        store.delete_manual(override)
        assert store.entries()[0].color == color("Updated source", 49)
        assert store.entries()[0].origin == "synced"
        assert store.entries()[0].id == "source:example-1"


def test_manual_colors_and_overrides_are_distinct():
    with ColorStore() as store:
        store.upsert_synced("example-1", color(), {})
        first = store.save_manual(color("First"))
        second = store.save_manual(color("Second"), transmission_distance=2.5)
        override = store.save_manual(color("Override"), source_id="example-1")
        updated = store.save_manual(color("Revised override"), source_id="example-1")
        assert override == updated
        assert len({first, second, override}) == 3
        entries = store.entries()
        assert {e.color.name for e in entries} == {
            "First",
            "Second",
            "Revised override",
        }
        standalone = next(e for e in entries if e.id == f"manual:{second}")
        assert standalone.source_id is None
        assert standalone.last_synced is None
        assert standalone.transmission_distance == 2.5


def test_override_requires_existing_source():
    with ColorStore() as store:
        with pytest.raises(sqlite3.IntegrityError):
            store.save_manual(color(), source_id="missing")
        assert store.entries() == []


def test_missing_measured_lab_remains_missing():
    hex_only = FilamentColor("Example", "Hex only", "PLA", None, "#123456")
    with ColorStore() as store:
        store.upsert_synced("example-1", hex_only, {"lab_l": None})
        assert store.entries()[0].color.lab is None
        assert store.entries()[0].color.hex_color == "#123456"
        store.save_manual(hex_only, source_id="example-1")
        assert store.entries()[0].color.lab is None


def test_canonical_hex_and_non_recycled_manual_ids():
    swatch = FilamentColor("Example", "Example", "PLA", None, "aBcDeF")
    with ColorStore() as store:
        first = store.save_manual(swatch)
        assert store.entries()[0].color.hex_color == "#ABCDEF"
        store.delete_manual(first)
        second = store.save_manual(swatch)
        assert first != second


def test_bad_sync_payload_leaves_existing_record_untouched():
    with ColorStore() as store:
        store.upsert_synced("example-1", color(), {})
        with pytest.raises(ValueError):
            store.upsert_synced(
                "example-1", color("Bad update"), {"value": float("nan")}
            )
        assert store.entries()[0].color == color()


@pytest.mark.parametrize("distance", [-1, float("nan"), float("inf")])
def test_rejects_invalid_transmission_distance(distance):
    with ColorStore() as store:
        with pytest.raises(ValueError):
            store.save_manual(color(), transmission_distance=distance)
        assert store.entries() == []


@pytest.mark.parametrize("source_id", ["", " ", None])
def test_rejects_empty_source_id(source_id):
    with ColorStore() as store, pytest.raises(ValueError):
        store.upsert_synced(source_id, color(), {})


@pytest.mark.parametrize(
    "lab", [Lab(-1, 0, 0), Lab(101, 0, 0), Lab(50, float("nan"), 0)]
)
def test_rejects_invalid_measurement(lab):
    with pytest.raises(ValueError):
        FilamentColor("Example", "Example", "PLA", lab, "#777777")


def test_public_search_reads_original_source_even_with_private_override():
    with ColorStore() as store:
        store.upsert_synced("sample", color("Public source"), {})
        store.save_manual(color("Private override"), source_id="sample")
        store.save_manual(color("Private standalone"))
        public, total = store.search(include_manual=False)
        assert total == 1 and public[0].color.name == "Public source"
        assert store.search(q="private", include_manual=False) == ([], 0)
        assert store.search(q="private")[1] == 2
        assert store.search(q="public") == ([], 0)


@pytest.mark.parametrize("query", ["magneta", "magnta", "magentta", "magentx"])
def test_search_accepts_one_typo_in_a_color_name_word(query):
    with ColorStore() as store:
        store.upsert_synced(
            "magenta",
            FilamentColor("Example", "Deep-Magenta", "Silk", None, "#B70891"),
            {"filament_type": {"parent_type": {"name": "PLA"}}},
        )
        matches, total = store.search(
            q=f"eXam DEEP {query.upper()} PLA", brand=" EXAMPLE ", filament_type="pla"
        )
        assert total == 1
        assert matches[0].id == "source:magenta"
        assert store.search(q=query, brand="eaxmple") == ([], 0)
        assert store.search(q=query, filament_type="slik") == ([], 0)
        assert store.search(q=f"light {query}") == ([], 0)


def test_search_preserves_literal_matches_and_limits_typo_matching_to_color_names():
    with ColorStore() as store:
        store.upsert_synced(
            "cyan",
            FilamentColor("Example", "Cyan", "Silk", None, "#ABCDEF"),
            {"filament_type": {"parent_type": {"name": "Nylon"}}},
        )
        store.upsert_synced("code", color("ABCDEX"), {})
        for query in ("cayn", "cya", "exam silk nylon abcdef", "#abcdef"):
            matches, total = store.search(q=query)
            assert total == 1
            assert matches[0].id == "source:cyan"
        for query in ("cay", "slik", "nylno", "eaxmple", "#abcdee", "abcdee", "orange"):
            assert store.search(q=query) == ([], 0)


def test_search_ranks_literal_matches_before_typos_on_every_page():
    with ColorStore() as store:
        for source_id, brand, name in [
            ("4", "A Brand", "Deap Magneta"),
            ("3", "B Brand", "Deep Magneta"),
            ("2", "B Brand", "Deep Magneta"),
            ("1", "Z Brand", "Deep Magenta"),
        ]:
            store.upsert_synced(
                source_id, FilamentColor(brand, name, "PLA", None, "#777777"), {}
            )
        for offset, source_id in enumerate(["1", "2", "3", "4"]):
            matches, total = store.search(q="deep magenta", limit=1, offset=offset)
            assert total == 4
            assert [entry.source_id for entry in matches] == [source_id]
        assert store.search(q="deep magenta", limit=1, offset=4) == ([], 4)


def test_search_applies_typos_only_to_the_visible_catalogue():
    with ColorStore() as store:
        store.upsert_synced("sample", color("Cyan"), {})
        store.save_manual(color("Magenta"), source_id="sample")
        store.save_manual(color("Dark Magenta"))
        assert store.search(q="magneta")[1] == 2
        assert store.search(q="magneta", include_manual=False) == ([], 0)
        assert store.search(q="cayn") == ([], 0)
        results, total = store.search(q="cayn", include_manual=False)
        assert total == 1
        assert results[0].origin == "synced"


def test_migration_preserves_old_rows_and_overrides(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE synced_swatches (source_id TEXT PRIMARY KEY, manufacturer TEXT,
            name TEXT, filament_type TEXT, l REAL, a REAL, b REAL, hex_color TEXT,
            raw_json TEXT, last_synced TEXT);
        CREATE TABLE manual_swatches (id INTEGER PRIMARY KEY, source_id TEXT UNIQUE
            REFERENCES synced_swatches(source_id), manufacturer TEXT, name TEXT,
            filament_type TEXT, l REAL, a REAL, b REAL, hex_color TEXT, transmission_distance REAL);
        CREATE VIEW filament_colors AS SELECT * FROM synced_swatches;
        INSERT INTO synced_swatches VALUES ('7','Example','Original','Silk',NULL,NULL,NULL,
            '#888888','{"filament_type":{"parent_type":{"name":"PLA"}},"td":2.1}','2026-01-01');
        INSERT INTO manual_swatches VALUES (1,'7','Private','Override','PETG',
            43,2,1,'#999999',2.3);
    """)
    conn.close()
    with ColorStore(path) as store:
        assert store.entries()[0].color.name == "Override"
        entry = store.search(filament_type="pla", include_manual=False)[0][0]
        assert entry.color.name == "Original" and entry.transmission_distance == 2.1
        assert entry.parent_type == "PLA"
        assert store.search(filament_type="pla") == ([], 0)
        store.delete_manual(1)
        assert store.entries() == [entry]
