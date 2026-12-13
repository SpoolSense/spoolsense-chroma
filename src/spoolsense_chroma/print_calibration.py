"""Exact-recipe lookup from independently measured printed sidewall swatches."""

from collections import defaultdict
from collections.abc import Sequence
from math import isclose, isfinite
from statistics import mean, median
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from .colors import Lab, delta_e_2000, hex_to_lab, validate_lab
from .limits import MAX_FILAMENTS
from .mixing import YuleNielsenMixingModel
from .swatches import MAX_SWATCHES

type Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
type Positive = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
type RecipeKey = tuple[tuple[int, int], ...]
type Coordinates = tuple[StrictFloat, StrictFloat, StrictFloat]
type SampleRole = Literal["lookup", "holdout"]
_MAX_SAMPLES = 256


class PrintContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    printer: Label
    process: Label
    nozzle_mm: Positive
    layer_height_mm: Positive
    slicer: Literal["bambu", "orca"]
    spool_ids: list[Label] = Field(min_length=1, max_length=MAX_FILAMENTS)


class _Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lab: Coordinates
    print_run: Label
    role: SampleRole

    @field_validator("lab")
    @classmethod
    def valid_lab(cls, value):
        validate_lab(Lab(*value))
        return value


class _RecipeSample(_Observation):
    indices: list[StrictInt] = Field(min_length=1, max_length=3)
    ratios: list[StrictFloat] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def validate_recipe(self) -> Self:
        # Use exactly the recipes accepted by the workbench and slicer exports.
        from .planner import RecipeOverride

        recipe = RecipeOverride(indices=self.indices, ratios=self.ratios)
        self.ratios = recipe.ratios
        return self


class _TileObservation(_Observation):
    tile_number: Annotated[StrictInt, Field(ge=1, le=MAX_SWATCHES)]


def _normalize_palette(filaments: Sequence[dict]) -> list[dict]:
    from .planner import FilamentInput

    return [FilamentInput.model_validate(f).model_dump(mode="json") for f in filaments]


def _key(indices: Sequence[int], ratios: Sequence[float]) -> RecipeKey:
    # RecipeOverride and grid candidates use whole percentages. The writer sorts
    # paired slots and shares before assigning a virtual slicer filament.
    return tuple(
        sorted((i, round(r * 100)) for i, r in zip(indices, ratios, strict=True))
    )


class PrintCalibrationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    name: Label
    context: PrintContext
    filaments: list[dict] = Field(min_length=1, max_length=MAX_FILAMENTS)
    instrument: Label
    illuminant: Literal["D65"]
    observer: Literal["2"]
    samples: list[_RecipeSample] = Field(min_length=1, max_length=_MAX_SAMPLES)

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value

    @field_validator("filaments")
    @classmethod
    def normalize_palette(cls, values):
        return _normalize_palette(values)

    @model_validator(mode="after")
    def validate_runs(self) -> Self:
        if len(self.context.spool_ids) != len(self.filaments):
            raise ValueError("Supply one physical spool identity per palette slot")
        roles_by_run = {}
        seen = set()
        for sample in self.samples:
            if max(sample.indices) >= len(self.filaments):
                raise ValueError("Printed recipe references a slot outside the palette")
            if roles_by_run.setdefault(sample.print_run, sample.role) != sample.role:
                raise ValueError("Reserve separate print runs for lookup and holdout")
            identity = (sample.print_run, _key(sample.indices, sample.ratios))
            if identity in seen:
                raise ValueError(
                    "Supply one measurement per physical recipe in each print run"
                )
            seen.add(identity)
        if "lookup" not in roles_by_run.values():
            raise ValueError("Supply at least one measured lookup recipe")
        return self


def _measured_recipes(
    profile: PrintCalibrationProfile,
) -> dict[RecipeKey, tuple[Lab, int]]:
    groups = defaultdict(list)
    for sample in profile.samples:
        if sample.role == "lookup":
            groups[_key(sample.indices, sample.ratios)].append(sample.lab)
    return {
        key: (
            Lab(*(mean(axis) for axis in zip(*rows, strict=True))),
            len(rows),
        )
        for key, rows in groups.items()
    }


class MeasuredRecipeLookup:
    def __init__(self, measured: dict[RecipeKey, tuple[Lab, int]]) -> None:
        self._measured = measured
        self.recipes = [
            {"indices": [i for i, _ in key], "ratios": [p / 100 for _, p in key]}
            for key in sorted(measured, key=lambda k: (len(k), k))
        ]

    def __call__(self, indices: Sequence[int], ratios: Sequence[float]) -> Lab | None:
        if (
            len(indices) != len(ratios)
            or any(type(index) is not int for index in indices)
            or any(
                type(r) not in (float, int)
                or not 0 < r <= 1
                or not isclose(r, round(r * 100) / 100, rel_tol=0, abs_tol=1e-10)
                for r in ratios
            )
        ):
            return None
        entry = self._measured.get(_key(indices, ratios))
        return entry[0] if entry else None


def build_lookup(
    profile: PrintCalibrationProfile, filaments: list[dict], context: PrintContext
) -> MeasuredRecipeLookup:
    """Bind exact measured recipes to a confirmed palette and physical print context."""
    if profile.context != context:
        raise ValueError(
            "Active print context or ordered physical spools differ from the calibration profile"
        )
    if profile.filaments != _normalize_palette(filaments):
        raise ValueError("Active filament palette differs from the calibration profile")
    return MeasuredRecipeLookup(_measured_recipes(profile))


def evaluate_profile(profile: PrintCalibrationProfile) -> dict:
    """Evaluate unseen print runs; compare the two models on the same covered tiles."""
    measured = _measured_recipes(profile)
    model = YuleNielsenMixingModel()
    filament_labs = [
        Lab(*f["lab"]) if f["lab_provenance"] == "measured" else hex_to_lab(f["hex"])
        for f in profile.filaments
    ]
    covered_baseline = []
    covered_lookup = []
    uncovered_baseline = []
    rows = []
    for sample in profile.samples:
        if sample.role != "holdout":
            continue
        actual = Lab(*sample.lab)
        baseline = model.predict(
            [filament_labs[i] for i in sample.indices], sample.ratios
        )
        baseline_error = delta_e_2000(actual, baseline)
        if not isfinite(baseline_error):
            raise ValueError("Printed Lab exceeds the numerical range for CIEDE2000")
        entry = measured.get(_key(sample.indices, sample.ratios))
        lookup_error = None
        if entry:
            lookup_error = delta_e_2000(actual, entry[0])
            if not isfinite(lookup_error):
                raise ValueError(
                    "Printed Lab exceeds the numerical range for CIEDE2000"
                )
            covered_baseline.append(baseline_error)
            covered_lookup.append(lookup_error)
        else:
            uncovered_baseline.append(baseline_error)
        rows.append(
            {
                "print_run": sample.print_run,
                "indices": sample.indices,
                "ratios": sample.ratios,
                "measured_lab": list(actual),
                "baseline_lab": list(baseline),
                "baseline_delta_e_2000": baseline_error,
                "lookup_lab": list(entry[0]) if entry else None,
                "lookup_delta_e_2000": lookup_error,
                "lookup_replicates": entry[1] if entry else 0,
            }
        )
    return {
        "lookup_samples": sum(count for _, count in measured.values()),
        "lookup_runs": len(
            {s.print_run for s in profile.samples if s.role == "lookup"}
        ),
        "lookup_recipes": len(measured),
        "holdout_samples": len(rows),
        "holdout_runs": len({row["print_run"] for row in rows}),
        "covered_holdout_samples": len(covered_lookup),
        "uncovered_holdout_samples": len(uncovered_baseline),
        "paired_baseline_median_delta_e_2000": median(covered_baseline)
        if covered_baseline
        else None,
        "paired_lookup_median_delta_e_2000": median(covered_lookup)
        if covered_lookup
        else None,
        "uncovered_baseline_median_delta_e_2000": median(uncovered_baseline)
        if uncovered_baseline
        else None,
        "holdout": rows,
    }


class _Tile(BaseModel):
    # Exported keys include targets and predictions; the recorded physical recipe
    # is the only color-key information used to associate a measured tile.
    number: Annotated[StrictInt, Field(ge=1, le=MAX_SWATCHES)]
    physical_slots: list[Annotated[StrictInt, Field(ge=1, le=MAX_FILAMENTS)]] = Field(
        min_length=1, max_length=3
    )
    ratios: list[StrictFloat] = Field(min_length=1, max_length=3)


class _ColorKey(BaseModel):
    slicer: Literal["bambu", "orca"]
    filaments: list[dict] = Field(min_length=1, max_length=MAX_FILAMENTS)
    tiles: list[_Tile] = Field(min_length=1, max_length=MAX_SWATCHES)
    print_context: PrintContext | None = None


class PrintCalibrationBuildInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label
    key: dict
    context: PrintContext
    instrument: Label
    observations: list[dict] = Field(min_length=1, max_length=_MAX_SAMPLES)


def profile_from_key(
    key: dict,
    *,
    name: str,
    context: PrintContext,
    instrument: str,
    observations: list[dict],
) -> PrintCalibrationProfile:
    """Use numbered recipes from an extracted swatch bundle color-key.json."""
    color_key = _ColorKey.model_validate(key)
    if color_key.slicer != context.slicer:
        raise ValueError("Swatch key slicer differs from the active print context")
    if color_key.print_context is not None and color_key.print_context != context:
        raise ValueError(
            "Swatch key print context differs from the active print context"
        )
    filaments = []
    for i, filament in enumerate(color_key.filaments, start=1):
        if type(filament.get("slot")) is not int or filament["slot"] != i:
            raise ValueError(
                "Swatch key requires consecutive physical slots in palette order"
            )
        filaments.append({k: v for k, v in filament.items() if k != "slot"})
    from .planner import RecipeOverride

    tiles = {}
    for tile in color_key.tiles:
        if max(tile.physical_slots) > len(filaments):
            raise ValueError(
                "Swatch key references a physical slot outside the palette"
            )
        tiles[tile.number] = RecipeOverride(
            indices=[slot - 1 for slot in tile.physical_slots], ratios=tile.ratios
        )
    if set(tiles) != set(range(1, len(color_key.tiles) + 1)):
        raise ValueError(
            "Swatch key requires distinct consecutive tile numbers starting at one"
        )
    if not isinstance(observations, list) or not 1 <= len(observations) <= _MAX_SAMPLES:
        raise ValueError(
            f"Supply between 1 and {_MAX_SAMPLES} measured tile observations"
        )
    samples = []
    for row in observations:
        observation = _TileObservation.model_validate(row)
        tile = tiles.get(observation.tile_number)
        if tile is None:
            raise ValueError("Measured tile number does not exist in the swatch key")
        samples.append(
            {
                **observation.model_dump(exclude={"tile_number"}),
                "indices": tile.indices,
                "ratios": tile.ratios,
            }
        )
    return PrintCalibrationProfile.model_validate(
        {
            "schema_version": 1,
            "name": name,
            "context": context,
            "instrument": instrument,
            "filaments": filaments,
            "illuminant": "D65",
            "observer": "2",
            "samples": samples,
        }
    )
