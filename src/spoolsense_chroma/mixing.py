"""Prediction interface and a simple reference model for filament recipes."""

import math
from typing import Protocol

from .colors import Lab, validate_lab


class MixingModel(Protocol):
    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
        """Predict Lab from paired swatches and nonnegative relative amounts."""
        ...


class NaiveLabMixingModel:
    """Weighted arithmetic mean in Lab, a baseline for testing recipe search.

    Physical effects such as pigment absorption and layer transmission require
    a calibrated model.
    """

    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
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
        weights = [amount / total for amount in scaled]
        l_star, a_star, b_star = (
            math.sumprod(channel, weights) for channel in zip(*filaments)
        )
        # Rounding a convex combination of whites can put L* just above 100.
        return Lab(min(100.0, l_star), a_star, b_star)
