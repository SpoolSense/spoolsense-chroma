"""Compare mixing models against the datasets in docs/color-prediction.md."""

import argparse
import json
from pathlib import Path
from typing import NamedTuple

import numpy as np
from colour.difference import delta_E_CIE2000

from spoolsense_chroma.colors import Lab, hex_to_lab
from spoolsense_chroma.mixing import (
    MixingModel,
    NaiveLabMixingModel,
    PrusaLayerMixingModel,
    YuleNielsenMixingModel,
)
from spoolsense_chroma.rahb_mixing import RahbMixingModel


class Recipe(NamedTuple):
    filaments: list[Lab]
    ratios: list[float]
    measured: Lab


def _prusa_lab(values: dict[str, float]) -> Lab:
    return Lab(values["L"], values["a"], values["b"])


def _load_prusa(path: Path) -> list[Recipe]:
    recipes = []
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            entry = json.loads(line)
            components = entry["combinations"]
            if 2 <= len(components) <= 3:
                recipes.append(
                    Recipe(
                        [_prusa_lab(component["lab"]) for component in components],
                        [component["ratio"] for component in components],
                        _prusa_lab(entry["lab"]),
                    )
                )
    return recipes


def _load_bambu(path: Path) -> dict[str, list[Recipe]]:
    palettes: dict[str, list[Recipe]] = {}
    with path.open(encoding="utf-8") as source:
        for entry in json.load(source)["entries"]:
            components = entry["components"]
            if entry["source"] == "measured" and 2 <= len(components) <= 3:
                palettes.setdefault(entry["mode"], []).append(
                    Recipe(
                        [hex_to_lab(component["rgb"]) for component in components],
                        entry["ratios"],
                        Lab(*entry["measured_lab"]),
                    )
                )
    return palettes


def _predictions(model: MixingModel, recipes: list[Recipe]) -> np.ndarray:
    return np.asarray([model.predict(row.filaments, row.ratios) for row in recipes])


def _median_prediction_error(model: MixingModel, recipes: list[Recipe]) -> float:
    measured = np.asarray([row.measured for row in recipes])
    return float(np.median(delta_E_CIE2000(measured, _predictions(model, recipes))))


def _median_selection_error(
    model: MixingModel, candidates: list[Recipe], targets: list[Recipe]
) -> float:
    target_labs = np.asarray([row.measured for row in targets])
    candidate_labs = np.asarray([row.measured for row in candidates])
    predicted = _predictions(model, candidates)
    distances = delta_E_CIE2000(target_labs[:, None, :], predicted[None, :, :])
    selected = distances.argmin(axis=1)
    return float(np.median(delta_E_CIE2000(target_labs, candidate_labs[selected])))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prusa_holdout", type=Path, help="Prusa holdout-set.jsonl")
    parser.add_argument(
        "bambu_recipes", type=Path, help="Bambu standard_color_recipes.json"
    )
    args = parser.parse_args()

    models = (
        NaiveLabMixingModel(),
        YuleNielsenMixingModel(),
        PrusaLayerMixingModel(),
        RahbMixingModel(),
    )
    bambu = _load_bambu(args.bambu_recipes)
    bambu_all = [recipe for recipes in bambu.values() for recipe in recipes]
    prediction_groups = {
        "Prusa holdout": _load_prusa(args.prusa_holdout),
        "Bambu all": bambu_all,
        **bambu,
    }
    columns = "Lab average | Yule–Nielsen | Prusa corrections | Rahb polynomial"
    print("Median ΔE00 at measured proportions")
    print(f"Dataset | Recipes | {columns}")
    for name, rows in prediction_groups.items():
        errors = " | ".join(
            f"{_median_prediction_error(model, rows):.2f}" for model in models
        )
        print(f"{name} | {len(rows)} | {errors}")

    print("\nMedian measured ΔE00 of recipes selected on the 10% grid")
    print(f"Bambu palette | Targets | Candidates | {columns}")
    for name, rows in bambu.items():
        candidates = []
        targets = []
        for row in rows:
            if all(ratio % 10 == 0 for ratio in row.ratios):
                candidates.append(row)
            else:
                targets.append(row)
        errors = " | ".join(
            f"{_median_selection_error(model, candidates, targets):.1f}"
            for model in models
        )
        print(f"{name} | {len(targets)} | {len(candidates)} | {errors}")


if __name__ == "__main__":
    main()
