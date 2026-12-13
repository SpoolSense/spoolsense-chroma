"""Prediction models for filament recipes."""

import math
from functools import lru_cache
from typing import Protocol

from colour.models import eotf_sRGB

from .colors import SRGB, Lab, lab_to_srgb, linear_srgb_to_lab, validate_lab


class MixingModel(Protocol):
    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
        """Predict Lab from paired swatches and nonnegative relative amounts."""
        ...


class IndexedMixingModel(Protocol):
    def predict_recipe(self, filaments: list[Lab], indices, ratios) -> Lab:
        """Predict using selected colors and properties keyed by physical slot."""
        ...


def _normalized_weights(filaments: list[Lab], ratios: list[float]) -> list[float]:
    if not filaments or len(filaments) != len(ratios):
        raise ValueError("supply one ratio per filament and at least one filament")
    for filament in filaments:
        validate_lab(filament)
    if not all(math.isfinite(ratio) and ratio >= 0 for ratio in ratios):
        raise ValueError("ratios must be finite and nonnegative")
    largest = max(ratios)
    if largest == 0:
        raise ValueError("at least one ratio must be positive")

    # Scale first so summing large relative amounts cannot overflow.
    scaled = [ratio / largest for ratio in ratios]
    total = math.fsum(scaled)
    return [amount / total for amount in scaled]


class NaiveLabMixingModel:
    """Weighted arithmetic mean in Lab, a baseline for testing recipe search.

    Physical effects such as pigment absorption and layer transmission require
    a calibrated model.
    """

    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
        weights = _normalized_weights(filaments, ratios)
        l_star, a_star, b_star = (
            math.sumprod(channel, weights) for channel in zip(*filaments)
        )
        # Rounding a convex combination of whites can put L* just above 100.
        return Lab(min(100.0, l_star), a_star, b_star)


def _cube_root_rgb(lab: Lab) -> SRGB:
    rgb = lab_to_srgb(lab)
    if not all(math.isfinite(channel) for channel in rgb):
        raise ValueError("Lab coordinates exceed the numerical range for sRGB")
    r, g, b = eotf_sRGB(rgb)
    return math.cbrt(r), math.cbrt(g), math.cbrt(b)


class YuleNielsenMixingModel:
    """Estimate sidewall color for thin, interleaved layers using Yule–Nielsen n=3."""

    def __init__(self):
        # The solver reuses each swatch across many recipes in one search.
        self._cube_root_rgb = lru_cache(maxsize=128)(_cube_root_rgb)

    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
        normalized = _normalized_weights(filaments, ratios)
        active_pairs = [
            (Lab(*filament), weight)
            for filament, weight in zip(filaments, normalized)
            if weight > 0
        ]
        active, weights = zip(*active_pairs)
        first = active[0]
        if all(lab == first for lab in active):
            return first

        # Yule–Nielsen halftone prediction with the exponent fitted by Prusa.
        roots = [self._cube_root_rgb(lab) for lab in active]
        r, g, b = (
            min(1.0, math.sumprod(channel, weights) ** 3) for channel in zip(*roots)
        )
        return self._adjust_prediction(linear_srgb_to_lab((r, g, b)), active, weights)

    def _adjust_prediction(
        self, prediction: Lab, filaments: tuple[Lab, ...], weights: tuple[float, ...]
    ) -> Lab:
        return prediction


class PrusaLayerMixingModel(YuleNielsenMixingModel):
    """Sidewall prediction with Prusa's corrections fitted to Prusament PLA.

    Adapted from the MIT-licensed prusa-fdm-mixer at 79565bb00733.
    See prusa-fdm-mixer-LICENSE.txt and docs/color-prediction.md.
    """

    def _adjust_prediction(
        self, prediction: Lab, filaments: tuple[Lab, ...], weights: tuple[float, ...]
    ) -> Lab:
        l_star, a_star, b_star = prediction

        # Prusa's corrections peak for equal shares and fade near pure colors.
        count = len(filaments)
        balance = min(1.0, math.prod(count * weight for weight in weights))
        strength = 1.375 * balance
        lightness = [lab.l for lab in filaments]
        gap = max(lightness) - min(lightness)
        lightness_delta = -0.0477 * gap - 2.112 - 0.060 * max(0.0, gap - 15.0)
        l_star += strength * lightness_delta

        chroma = math.hypot(a_star, b_star)
        if chroma >= 0.01:
            corrected_chroma = max(0.0, chroma + strength * (0.2780 * l_star - 15.580))
            scale = corrected_chroma / chroma
            a_star *= scale
            b_star *= scale
            if corrected_chroma >= 1.0:
                angle = math.atan2(b_star, a_star)
                hue = math.degrees(angle) % 360.0
                cyan_weight = max(0.0, 1.0 - abs(hue - 210.0) / 30.0)
                if cyan_weight > 0:
                    angle += math.radians(10.38 * cyan_weight * balance)
                    a_star = corrected_chroma * math.cos(angle)
                    b_star = corrected_chroma * math.sin(angle)

        return Lab(min(100.0, max(0.0, l_star)), a_star, b_star)
