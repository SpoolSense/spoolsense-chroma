"""Validate filament palettes and plan recipes for the CLI and HTTP API."""

from __future__ import annotations

from math import isclose
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StrictBool,
    field_validator,
    model_validator,
)

from .colors import Lab, hex_to_lab, hex_to_srgb, srgb_to_hex, validate_lab
from .limits import MAX_FILAMENTS
from .measurements import validate_derived_lab
from .mixing import YuleNielsenMixingModel
from .print_calibration import (
    MeasuredRecipeLookup,
    PrintCalibrationProfile,
    PrintContext,
    build_lookup,
)
from .response_profile import PrintedResponseMixingModel, PrintedResponseProfile
from .scanner_mixing import SCANNER_LAYER_MODEL_ID, ScannerSidewallLayerModel
from .solver import evaluate_recipe, solve_recipe_plan
from .td_mixing import PredictionSettings, TDSidewallMixingModel


class FilamentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=120)
    manufacturer: str = Field(default="Manual", min_length=1, max_length=120)
    material: str = Field(default="PLA", min_length=1, max_length=80)
    hex: str
    lab: tuple[float, float, float] | None = None
    lab_provenance: Literal["measured", "derived"] | None = None
    td_mm: float | None = Field(default=None, ge=0, strict=True)
    simulated: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def color_provenance(self):
        if self.lab is None:
            if self.lab_provenance is not None:
                raise ValueError("Lab provenance requires Lab coordinates")
        elif self.lab_provenance is None:
            # Existing API callers supplied measured Lab before provenance was explicit.
            self.lab_provenance = "measured"
        elif self.lab_provenance == "derived":
            validate_derived_lab(self.hex, self.lab)
        return self

    @field_validator("hex")
    @classmethod
    def valid_hex(cls, value: str) -> str:
        return srgb_to_hex(hex_to_srgb(value))

    @field_validator("lab")
    @classmethod
    def valid_lab(cls, value):
        if value is not None:
            validate_lab(Lab(*value))
        return value

    @field_validator("name", "manufacturer", "material")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank")
        return value.strip()


class RecipeOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    indices: list[Annotated[int, Field(ge=0, lt=MAX_FILAMENTS, strict=True)]] = Field(
        min_length=1, max_length=3
    )
    ratios: list[
        Annotated[float, Field(gt=0, le=1, strict=True, allow_inf_nan=False)]
    ] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def valid_recipe(self):
        if len(self.indices) != len(self.ratios):
            raise ValueError("Supply one ratio per physical slot")
        if len(set(self.indices)) != len(self.indices):
            raise ValueError("Choose distinct physical slots")

        percentages = [round(ratio * 100) for ratio in self.ratios]
        ratios = [percentage / 100 for percentage in percentages]
        if any(
            not isclose(ratio, rounded, rel_tol=0, abs_tol=1e-10)
            for ratio, rounded in zip(self.ratios, ratios, strict=True)
        ):
            raise ValueError("Use whole percentage points for recipe ratios")
        if sum(percentages) != 100:
            raise ValueError("Recipe ratios must total 100 percent")
        if len(percentages) > 1 and min(percentages) < 10:
            raise ValueError("Each mixed component must have at least 10 percent")
        self.ratios = ratios
        return self


class SolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: list[str] = Field(min_length=1, max_length=256)
    filaments: list[FilamentInput] = Field(min_length=1, max_length=MAX_FILAMENTS)
    step_percent: int = Field(default=10, strict=True)
    max_components: int = Field(default=3, ge=1, le=3, strict=True)
    prefer_fewer_filaments: StrictBool = False
    max_extra_delta_e: float = Field(
        default=2.0, ge=0, le=5, strict=True, allow_inf_nan=False
    )
    overrides: dict[str, RecipeOverride] = Field(default_factory=dict, max_length=256)
    calibration: PrintCalibrationProfile | None = None
    response_profile: PrintedResponseProfile | None = None
    print_context: PrintContext | None = None
    prediction: PredictionSettings = Field(default_factory=PredictionSettings)
    _calibration_lookup: MeasuredRecipeLookup | None = PrivateAttr(default=None)

    @field_validator("targets")
    @classmethod
    def valid_targets(cls, values: list[str]) -> list[str]:
        return [srgb_to_hex(hex_to_srgb(value)) for value in values]

    @field_validator("step_percent")
    @classmethod
    def valid_step(cls, value: int) -> int:
        if value not in (5, 10, 20, 25, 50):
            raise ValueError("Choose a grid step of 5, 10, 20, 25 or 50 percent")
        return value

    @model_validator(mode="after")
    def valid_overrides(self):
        if not self.overrides:
            return self
        targets = set(self.targets)
        overrides = {}
        for color, recipe in self.overrides.items():
            target = srgb_to_hex(hex_to_srgb(color))
            if target not in targets:
                raise ValueError(f"Override color {target} must be a requested target")
            if target in overrides:
                raise ValueError(f"Choose only one override for target {target}")
            if max(recipe.indices) >= len(self.filaments):
                raise ValueError(
                    f"Override for {target} uses a slot outside the palette"
                )
            if len(recipe.indices) > self.max_components:
                raise ValueError(f"Override for {target} exceeds max_components")
            overrides[target] = recipe
        self.overrides = overrides
        return self

    @model_validator(mode="after")
    def valid_calibration(self):
        if (self.prediction.mode == "spool-response") != (self.response_profile is not None):
            raise ValueError("Choose spool-response prediction with a printed response profile")
        if self.response_profile is not None:
            if self.print_context is None:
                raise ValueError("Confirm the active print context for the response profile")
            self.response_profile.check_binding(
                [f.model_dump(mode="json") for f in self.filaments], self.print_context
            )
        elif (self.calibration is None) != (self.print_context is None):
            raise ValueError(
                "Supply both the calibration profile and active print context"
            )
        if self.calibration is not None:
            self._calibration_lookup = build_lookup(
                self.calibration,
                [filament.model_dump(mode="json") for filament in self.filaments],
                self.print_context,
            )
        return self


def _solve(body: SolveInput) -> dict:
    lookup = body._calibration_lookup
    mix_model = "yule-nielsen-n3"
    if lookup is None:
        color_warning = "Experimental layer-mixing model: sidewall color estimates are not calibrated for your filaments or printer."
    else:
        mix_model += "+measured-lookup"
        color_warning = "Measured sidewall lookup applies only to exact recipes in this print context. Other recipes use uncalibrated layer estimates."
    warnings = [
        color_warning,
        "Check physical slot mapping in the slicer before printing.",
        "Filament usage counts physical slots. Tool changes and purge amounts require a sliced project.",
    ]
    if any(f.simulated for f in body.filaments):
        warnings.append("Simulation data is included. These recipes are not based on physical measurements.")
    if any(f.lab_provenance != "measured" for f in body.filaments):
        warnings.append(
            "Some filament colors use screen hex values rather than measured Lab."
        )
    if len({f.material.casefold() for f in body.filaments}) > 1:
        warnings.append(
            "Mixed materials selected. Use compatible filaments of the same material."
        )
    scanner_prediction = body.prediction.mode == "td1s-sidewall"
    labs = [
        Lab(*f.lab)
        if f.lab_provenance == "measured" and not scanner_prediction
        else hex_to_lab(f.hex)
        for f in body.filaments
    ]
    baseline = YuleNielsenMixingModel()
    model = baseline
    if body.response_profile is not None:
        model = PrintedResponseMixingModel(body.response_profile)
        mix_model = body.response_profile.model + ("+measured-lookup" if lookup else "")
        warnings[0] = (
            "Sidewall predictions use photo-derived endpoints and optical factors "
            "for the confirmed spools and print process."
        )
        if lookup is not None:
            warnings.append("Exact measured printed recipes take precedence over photo estimates.")
    elif scanner_prediction:
        model = ScannerSidewallLayerModel([f.td_mm for f in body.filaments])
        mix_model = SCANNER_LAYER_MODEL_ID + ("+measured-lookup" if lookup else "")
        warnings[0] = (
            "Preview: a shared sidewall estimate from TD1S color and TD. "
            "Developed against printed test recipes; accuracy on other spools "
            "and print settings is not established. Saved readings stay unchanged."
        )
        warnings.append("Use device-reported hex and TD in each slot for TD1S sidewall prediction. Catalogue colors are not suitable inputs. Separately measured Lab is ignored in this mode.")
        if lookup is not None:
            warnings.append("Exact measured printed recipes take precedence over the TD1S sidewall estimate.")
        if any(f.td_mm is None for f in body.filaments):
            warnings.append("TD1S recipes with missing TD use scanner hex alone for color prediction. This mixes prediction methods during recipe selection.")
    elif body.prediction.mode == "td-experimental":
        model = TDSidewallMixingModel([f.td_mm for f in body.filaments], body.prediction)
        mix_model = "td-neighbor-v1" + ("+measured-lookup" if lookup else "")
        warnings[0] = (
            "Experimental TD sensitivity model; accuracy has not been validated. "
            "Effective optical path and cross-band fraction are trial assumptions, "
            "not measured geometry or slicer settings."
        )
        if lookup is not None:
            warnings.append("Exact measured printed recipes take precedence over the TD hypothesis.")
        if any(f.td_mm is None for f in body.filaments):
            warnings.append("Recipes with any missing TD use color-only predictions. This mixes prediction methods during recipe selection.")
    automatic_recipes, baseline_slots = solve_recipe_plan(
        [hex_to_lab(target) for target in body.targets if target not in body.overrides],
        labs,
        step_percent=body.step_percent,
        max_components=body.max_components,
        model=model,
        measured_lookup=lookup,
        additional_recipes=lookup.recipes if lookup is not None else (),
        prefer_fewer_filaments=body.prefer_fewer_filaments,
        max_extra_delta_e=body.max_extra_delta_e,
        pinned_slots=frozenset(
            slot for override in body.overrides.values() for slot in override.indices
        ),
    )
    automatic = iter(automatic_recipes)
    recipes = []
    for target in body.targets:
        override = body.overrides.get(target)
        if override is None:
            recipe = next(automatic)
        else:
            recipe = evaluate_recipe(
                hex_to_lab(target),
                labs,
                override.indices,
                override.ratios,
                model=model,
                measured_lookup=lookup,
            )
        source = body.prediction.mode
        if recipe.get("calibrated"):
            source = "measured-recipe"
        elif isinstance(model, (TDSidewallMixingModel, ScannerSidewallLayerModel)):
            source = model.source(recipe["indices"], recipe["ratios"])
        comparison = evaluate_recipe(
            hex_to_lab(target), labs, recipe["indices"], recipe["ratios"], model=baseline
        )
        recipes.append({
            **recipe,
            "overridden": override is not None,
            "prediction_source": source,
            "color_only_comparison": {
                "input_basis": "scanner-hex" if scanner_prediction else "palette",
                "predicted_hex": comparison["predicted_hex"],
                "predicted_lab": comparison["predicted_lab"],
                "delta_e": comparison["delta_e"],
            },
        })
        if scanner_prediction:
            singles = [
                evaluate_recipe(
                    hex_to_lab(target), labs, [slot], [1.0], model=model,
                    measured_lookup=lookup,
                )
                for slot in range(len(labs))
            ]
            recipes[-1]["single_filament_alternative"] = min(
                singles, key=lambda single: single["delta_e"]
            )
    used_slots = sorted(
        {index + 1 for recipe in recipes for index in recipe["indices"]}
    )
    result = {
        "mix_model": mix_model,
        "prediction": body.prediction.model_dump(mode="json"),
        "recipes": recipes,
        "warnings": warnings,
        "filament_usage": {
            "used_slots": used_slots,
            "count": len(used_slots),
            "baseline_count": len(baseline_slots),
            "max_extra_delta_e": body.max_extra_delta_e,
            "preference_enabled": body.prefer_fewer_filaments,
        },
    }
    if body.response_profile is not None:
        result["response_profile"] = body.response_profile.model_dump(mode="json")
        result["print_context"] = body.print_context.model_dump(mode="json")
    if lookup is not None:
        result["calibration_summary"] = {
            "name": body.calibration.name,
            "context": body.print_context.model_dump(mode="json"),
            "lookup_recipes": len(lookup.recipes),
            "calibrated_targets": sum(recipe["calibrated"] for recipe in recipes),
            "target_count": len(recipes),
        }
    return result
