import pytest
from fastapi.testclient import TestClient

from spoolsense_chroma.advisor import AdvisorInput, advise
from spoolsense_chroma.app import create_app
from spoolsense_chroma.planner import SolveInput, _solve
from spoolsense_chroma.storage import ColorStore, FilamentColor
from spoolsense_chroma.sync import catalogue_path


def seed(path, entries):
    with ColorStore(catalogue_path(path, "ofd")) as store:
        for index, (name, color, material) in enumerate(entries):
            store.upsert_synced(
                str(index), FilamentColor("Fixture", name, material, None, color), {}
            )


def settings(**changes):
    return {
        "targets": ["#FF0000", "#0000FF"],
        "filaments": [{"name": "Black", "hex": "#000000"}],
        "max_components": 1,
        **changes,
    }


def test_surface_weighted_rank_and_independent_solver_comparison(tmp_path):
    path = tmp_path / "db"
    seed(
        path,
        [
            ("Red", "#FF0000", "PLA"),
            ("Blue", "#0000FF", "PLA"),
            ("Wrong material", "#00FF00", "PETG"),
            ("Duplicate red", "#FF0000", "PLA"),
        ],
    )
    body = AdvisorInput(**settings(areas=[1000, 1]))
    report = advise(body, path)
    assert report["results"][0]["filament"]["hex"] == "#FF0000"
    assert report["eligible"] == report["evaluated"] == 2
    assert report["weighting"] == "surface_area"
    for row in report["results"]:
        extended = SolveInput.model_validate(
            settings(filaments=[*settings()["filaments"], row["filament"]])
        )
        distances = [r["delta_e"] for r in _solve(extended)["recipes"]]
        assert row["target_delta_e"] == pytest.approx(distances)
        assert row["after"]["weighted_mean_delta_e"] == pytest.approx(
            (1000 * distances[0] + distances[1]) / 1001
        )
    reverse = advise(AdvisorInput(**settings(areas=[1, 1000])), path)
    assert reverse["results"][0]["filament"]["hex"] == "#0000FF"


def test_new_slot_mixed_search_matches_full_extended_solver_and_pins_overrides(
    tmp_path,
):
    path = tmp_path / "db"
    seed(path, [("White", "#FFFFFF", "PLA")])
    body = AdvisorInput(
        **settings(
            targets=["#777777", "#FFFFFF"],
            max_components=3,
            overrides={"#FFFFFF": {"indices": [0], "ratios": [1.0]}},
        )
    )
    report = advise(body, path)
    row = report["results"][0]
    values = body.model_dump(include=set(SolveInput.model_fields), mode="json")
    values["filaments"].append(row["filament"])
    expected = _solve(SolveInput.model_validate(values))
    assert row["target_delta_e"] == pytest.approx(
        [r["delta_e"] for r in expected["recipes"]]
    )
    assert row["target_delta_e"][1] == pytest.approx(
        _solve(body)["recipes"][1]["delta_e"]
    )
    assert report["new_recipes_evaluated"] == 10


def test_public_advisor_excludes_private_manual_colors_and_overrides(tmp_path):
    path = tmp_path / "db"
    seed(path, [("Public white", "#FFFFFF", "PLA")])
    with ColorStore(catalogue_path(path, "ofd")) as store:
        store.save_manual(
            FilamentColor("Private", "Secret red", "PLA", None, "#FF0000"),
            source_id="0",
        )
        store.save_manual(
            FilamentColor("Private", "Secret blue", "PLA", None, "#0000FF")
        )
    public = advise(AdvisorInput(**settings()), path, public=True)
    private = advise(AdvisorInput(**settings()), path, public=False)
    assert public["eligible"] == 1
    assert "Private" not in str(public) and "Secret" not in str(public)
    assert private["eligible"] == 2


def test_shortlist_budget_and_missing_catalogue(tmp_path, monkeypatch):
    path = tmp_path / "db"
    body = AdvisorInput(**settings())
    with pytest.raises(ValueError, match="empty"):
        advise(body, path)
    assert not path.exists()
    seed(path, [("Red", "#FF0000", "PLA"), ("Blue", "#0000FF", "PLA")])
    monkeypatch.setattr("spoolsense_chroma.advisor.MAX_SHORTLIST", 1)
    result = advise(body, path)
    assert result["eligible"] == 2 and result["evaluated"] == 1
    assert any("not a search of every" in warning for warning in result["warnings"])


def test_all_pinned_or_matching_palette_has_no_recommended_change(tmp_path):
    path = tmp_path / "db"
    seed(path, [("Black", "#000000", "PLA"), ("Red", "#FF0000", "PLA")])
    body = AdvisorInput(
        **settings(
            targets=["#FF0000"],
            overrides={"#FF0000": {"indices": [0], "ratios": [1.0]}},
        )
    )
    assert advise(body, path)["results"] == []


def test_api_rejects_invalid_area_and_capacity_and_reports_missing_cache(tmp_path):
    with TestClient(
        create_app(tmp_path / "db", public=True), base_url="http://localhost"
    ) as client:
        assert client.post("/api/advisor", json=settings()).status_code == 400
        for changes in (
            {"areas": [0, 0]},
            {"areas": [-1, 1]},
            {"areas": [1]},
            {"source": "../private"},
            {"filaments": [{"name": "Black", "hex": "#000000"}] * 16},
            {
                "filaments": [
                    {"name": "Black", "hex": "#000000", "material": "PLA"},
                    {"name": "White", "hex": "#FFFFFF", "material": "PETG"},
                ]
            },
        ):
            assert (
                client.post("/api/advisor", json=settings(**changes)).status_code == 422
            )


def test_material_family_and_source_provenance_match_catalogue_picker(tmp_path):
    path = tmp_path / "db"
    with ColorStore(catalogue_path(path, "ofd")) as store:
        store.upsert_synced(
            "silk",
            FilamentColor("Fixture", "Silk red", "PLA Silk", None, "#FF0000"),
            {"filament_type": {"parent_type": {"name": "PLA"}}},
        )
        store.save_manual(
            FilamentColor("Fixture", "Local blue", "PLA", None, "#0000FF")
        )
    body = AdvisorInput(**settings())
    result = advise(body, path)
    matches = {r["filament"]["name"]: r for r in result["results"]}
    assert matches["Silk red"]["filament"]["material"] == "PLA"
    assert matches["Silk red"]["origin"] == "synced"
    assert matches["Local blue"]["origin"] == "manual"
    public = advise(body, path, public=True)
    assert [r["origin"] for r in public["results"]] == ["synced"]


@pytest.mark.parametrize(("red_weight", "pinned"), [(0, False), (1, True)])
def test_ignored_target_cannot_take_a_shortlist_place(
    tmp_path, monkeypatch, red_weight, pinned
):
    path = tmp_path / "db"
    seed(path, [("Gray", "#808080", "PLA"), ("Red", "#FF0000", "PLA")])
    monkeypatch.setattr("spoolsense_chroma.advisor.MAX_SHORTLIST", 1)
    body = AdvisorInput(
        **settings(
            targets=["#303030", "#FF0000"],
            areas=[1, red_weight],
            max_components=2,
            overrides={"#FF0000": {"indices": [0], "ratios": [1]}} if pinned else {},
        )
    )
    report = advise(body, path)
    assert [r["filament"]["name"] for r in report["results"]] == ["Gray"]
    assert report["results"][0]["weighted_improvement"] > 5


def test_color_only_baseline_ignores_fewer_filaments_and_skips_exact_targets(tmp_path):
    path = tmp_path / "db"
    seed(path, [("Red", "#FF0000", "PLA")])
    body = AdvisorInput(
        **settings(
            targets=["#777777", "#797979"],
            filaments=[
                {"name": "Gray", "hex": "#777777"},
                {"name": "Near gray", "hex": "#797979"},
            ],
            prefer_fewer_filaments=True,
        )
    )
    assert _solve(body)["filament_usage"]["count"] == 1
    report = advise(body, path)
    assert report["baseline"]["weighted_mean_delta_e"] == 0
    assert report["catalogue_matches"] == 1
    assert (
        report["scanned"] == report["evaluated"] == report["new_recipes_evaluated"] == 0
    )
    assert any("fewer-filaments" in warning for warning in report["warnings"])


def test_extra_target_comparisons_limit_full_grids(tmp_path, monkeypatch):
    path = tmp_path / "db"
    seed(path, [("Red", "#FF0000", "PLA"), ("Blue", "#0000FF", "PLA")])
    body = AdvisorInput(**settings(max_components=2))
    # Two targets x ten recipes per candidate. A second candidate exceeds 39.
    monkeypatch.setattr("spoolsense_chroma.advisor.MAX_RECIPE_TARGET_COMPARISONS", 39)
    report = advise(body, path)
    assert report["eligible"] == 2 and report["shortlist_limit"] == 1
    assert report["new_recipes_evaluated"] == 10
    assert report["recipe_target_comparisons"] == 20


def test_missing_cache_before_baseline_solve(tmp_path, monkeypatch):
    def unexpected_solve(_):
        pytest.fail("Missing catalogues should not incur a baseline grid solve")

    monkeypatch.setattr("spoolsense_chroma.advisor._solve", unexpected_solve)
    with pytest.raises(ValueError, match="catalogue is empty"):
        advise(AdvisorInput(**settings()), tmp_path / "db")
