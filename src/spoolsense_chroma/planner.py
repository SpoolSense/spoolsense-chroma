"""Validate filament palettes and plan recipes for the CLI and HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .colors import Lab, hex_to_lab, hex_to_srgb, srgb_to_hex, validate_lab
from .limits import MAX_FILAMENTS
from .measurements import validate_derived_lab
from .mixing import YuleNielsenMixingModel
from .solver import solve_recipes


class FilamentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=120)
    manufacturer: str = Field(default="Manual", min_length=1, max_length=120)
    material: str = Field(default="PLA", min_length=1, max_length=80)
    hex: str
    lab: tuple[float, float, float] | None = None
    lab_provenance: Literal["measured", "derived"] | None = None
    td_mm: float | None = Field(default=None, ge=0, strict=True)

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


class SolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: list[str] = Field(min_length=1, max_length=256)
    filaments: list[FilamentInput] = Field(min_length=1, max_length=MAX_FILAMENTS)
    step_percent: int = Field(default=10, strict=True)
    max_components: int = Field(default=3, ge=1, le=3, strict=True)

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


def _solve(body: SolveInput) -> dict:
    warnings = [
        "Experimental layer-mixing model: sidewall color estimates are not calibrated for your filaments or printer.",
        "Check physical slot mapping in the slicer before printing.",
    ]
    if any(f.lab_provenance != "measured" for f in body.filaments):
        warnings.append(
            "Some filament colors use screen hex values rather than measured Lab."
        )
    if len({f.material.casefold() for f in body.filaments}) > 1:
        warnings.append(
            "Mixed materials selected. Use compatible filaments of the same material."
        )
    labs = [
        Lab(*f.lab) if f.lab_provenance == "measured" else hex_to_lab(f.hex)
        for f in body.filaments
    ]
    return {
        "mix_model": "yule-nielsen-n3",
        "recipes": solve_recipes(
            [hex_to_lab(target) for target in body.targets],
            labs,
            step_percent=body.step_percent,
            max_components=body.max_components,
            model=YuleNielsenMixingModel(),
        ),
        "warnings": warnings,
    }
