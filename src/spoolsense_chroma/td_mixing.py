"""Opt-in lateral light-transfer hypothesis, not a calibrated print model."""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from .colors import Lab
from .mixing import YuleNielsenMixingModel, _normalized_weights


class PredictionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    mode: Literal["color-only", "td-experimental", "td1s-sidewall", "spool-response"] = "color-only"
    effective_path_mm: float = Field(default=0.2, gt=0, le=5, strict=True)
    cross_band_fraction: float = Field(default=0.5, ge=0, le=1, strict=True)

    @model_validator(mode="after")
    def response_mode_has_no_td_parameters(self):
        if self.mode in ("spool-response", "td1s-sidewall") and self.model_fields_set - {"mode"}:
            raise ValueError("TD settings only apply to TD prediction")
        return self

    @model_serializer(mode="wrap")
    def serialize_settings(self, handler):
        if self.mode in ("spool-response", "td1s-sidewall"):
            return {"mode": self.mode}
        return handler(self)


class TDSidewallMixingModel:
    """Approximate one neighboring-band encounter in cube-root linear RGB.

    TD is treated as a 5% transmission distance with exponential attenuation.
    An assumed fraction of paths from each exposed band samples an independent
    neighbor. A transparent band can adopt an opaque neighbor's color more than
    vice versa. This is a sensitivity hypothesis, not inferred layer geometry.
    Physical recipe ratios never change here. Slot indices keep identical colors
    with different TDs distinct. Any active unknown TD falls back to plain YN.
    """

    def __init__(
        self,
        td_mm: list[float | None],
        settings: PredictionSettings,
    ):
        self._baseline = YuleNielsenMixingModel()
        if any(
            t is not None
            and (type(t) not in (int, float) or not math.isfinite(t) or t < 0)
            for t in td_mm
        ):
            raise ValueError("TD must be finite and nonnegative, or unknown")
        self.settings = settings
        self.transmission = [
            None
            if t is None
            else 0.0
            if t == 0
            else math.exp(math.log(0.05) * settings.effective_path_mm / t)
            for t in td_mm
        ]

    def source(self, indices, ratios) -> str:
        active = [i for i, r in zip(indices, ratios, strict=True) if r > 0]
        if len(active) == 1:
            return "single-filament"
        if any(self.transmission[i] is None for i in active):
            return "color-only-missing-td"
        return "td-experimental"

    def predict_recipe(self, selected, indices, ratios) -> Lab:
        if len(selected) != len(indices) or any(
            type(i) is not int or not 0 <= i < len(self.transmission) for i in indices
        ):
            raise ValueError("Supply valid physical slot indices for the selected colors")
        weights = _normalized_weights(selected, ratios)
        if self.source(indices, weights) != "td-experimental":
            return self._baseline.predict(selected, ratios)
        # Zero-share slots, including unknown TD, contribute nothing.
        transmission = [
            self.transmission[i] if w else 0.0
            for i, w in zip(indices, weights, strict=True)
        ]
        average = math.sumprod(weights, transmission)
        fraction = self.settings.cross_band_fraction
        optical_weights = [
            w * (1 + fraction * (average - t))
            for w, t in zip(weights, transmission, strict=True)
        ]
        return self._baseline.predict(selected, optical_weights)
