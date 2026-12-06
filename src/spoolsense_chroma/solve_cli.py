"""Solve filament recipes from a local JSON settings file."""

import json
from pathlib import Path

from pydantic import ValidationError

MAX_SETTINGS_BYTES = 128 * 1024


def add_solve_command(commands):
    solve = commands.add_parser(
        "solve", help="Find color recipes for a filament palette"
    )
    solve.add_argument(
        "settings", type=Path, help="JSON file with targets and filaments"
    )
    solve.add_argument("--json", action="store_true", help="Output recipes as JSON")


def run_solve_command(args, parser):
    from .planner import SolveInput, _solve

    try:
        with args.settings.open("rb") as settings_file:
            data = settings_file.read(MAX_SETTINGS_BYTES + 1)
    except OSError as exc:
        parser.error(f"Cannot read solve settings: {exc}")
    if len(data) > MAX_SETTINGS_BYTES:
        parser.error(f"Solve settings exceed 128 KiB: {args.settings}")

    try:
        settings = SolveInput.model_validate_json(data)
        result = _solve(settings)
    except ValidationError as exc:
        details = []
        for error in exc.errors(
            include_url=False, include_context=False, include_input=False
        ):
            field = ".".join(map(str, error["loc"])) or "settings"
            details.append(f"{field}: {error['msg']}")
        parser.error(
            f"Invalid solve settings in {args.settings}:\n" + "\n".join(details)
        )
    except ValueError as exc:
        parser.error(f"Cannot solve recipes from {args.settings}: {exc}")

    recipes = [
        {"target_hex": target, **recipe}
        for target, recipe in zip(settings.targets, result["recipes"], strict=True)
    ]
    if args.json:
        result["recipes"] = recipes
        result["filaments"] = [
            filament.model_dump(mode="json") for filament in settings.filaments
        ]
        print(json.dumps(result, indent=2, allow_nan=False))
        return

    print(f"{'Target':<9} {'Predicted':<9} {'ΔE2000':>7}  {'Match':<10}  Recipe")
    for recipe in recipes:
        mix = ", ".join(
            f"Slot {index + 1} {ratio:.0%}"
            for index, ratio in zip(recipe["indices"], recipe["ratios"], strict=True)
        )
        match = "Poor match" if recipe["out_of_gamut"] else "-"
        print(
            f"{recipe['target_hex']:<9} {recipe['predicted_hex']:<9} "
            f"{recipe['delta_e']:>7.2f}  {match:<10}  {mix}"
        )
    print()
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
