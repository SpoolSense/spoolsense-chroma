"""Photo-derived endpoints and optical response for a specific sidewall print setup."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .colors import Lab, hex_to_lab, hex_to_srgb, srgb_to_hex
from .limits import MAX_FILAMENTS
from .mixing import YuleNielsenMixingModel
from .print_calibration import Label, PrintContext, _normalize_palette


class SlotResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    hex: str
    optical_factor: float = Field(strict=True, ge=0.02, le=50)

    @field_validator("hex")
    @classmethod
    def normalize_hex(cls, value: str) -> str:
        return srgb_to_hex(hex_to_srgb(value))


class PrintedResponseProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    model: Literal["spool-response-n3-v1"]
    provenance: Literal["camera-estimate"]
    name: Label
    evidence: Label
    context: PrintContext
    filaments: list[dict] = Field(min_length=1, max_length=MAX_FILAMENTS)
    response: list[SlotResponse] = Field(min_length=1, max_length=MAX_FILAMENTS)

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
    def ordered_slots(self) -> Self:
        if len(self.filaments) != len(self.context.spool_ids) or len(
            self.response
        ) != len(self.filaments):
            raise ValueError(
                "Supply one physical spool and one response per palette slot"
            )
        return self

    def check_binding(self, filaments: list[dict], context: PrintContext) -> None:
        if context != self.context:
            raise ValueError(
                "Active print context or ordered spools differ from the response profile"
            )

        # A display name can change while the physical spool and its readings stay the same.
        def binding(row):
            return {key: value for key, value in row.items() if key != "name"}

        if list(map(binding, filaments)) != list(map(binding, self.filaments)):
            raise ValueError(
                "Active filament palette differs from the response profile"
            )


class PrintedResponseMixingModel:
    def __init__(self, profile: PrintedResponseProfile):
        self.endpoints = tuple(hex_to_lab(slot.hex) for slot in profile.response)
        self.factors = tuple(slot.optical_factor for slot in profile.response)
        self.baseline = YuleNielsenMixingModel()

    def predict_recipe(self, selected, indices, ratios) -> Lab:
        if len(selected) != len(indices) or any(
            type(i) is not int or not 0 <= i < len(self.endpoints) for i in indices
        ):
            raise ValueError(
                "Supply valid physical slot indices for the selected colors"
            )
        endpoints = [self.endpoints[i] for i in indices]
        weighted = [r * self.factors[i] for i, r in zip(indices, ratios, strict=True)]
        return self.baseline.predict(endpoints, weighted)
