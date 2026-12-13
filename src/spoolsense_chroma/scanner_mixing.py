"""Experimental sidewall color prediction from scanner color and TD."""

import math
from collections.abc import Sequence
from colorsys import hsv_to_rgb, rgb_to_hsv
from functools import lru_cache

from colour.models import eotf_sRGB

from .colors import SRGB, Lab, lab_to_srgb, linear_srgb_to_lab, srgb_to_lab
from .mixing import PrusaLayerMixingModel, YuleNielsenMixingModel, _normalized_weights

SCANNER_SIDEWALL_MODEL_ID = "td1s-sidewall-v1"
SCANNER_LAYER_MODEL_ID = "td1s-layer-v1"

_EFFECTIVE_PATH_MM = 0.2
_SATURATION_EXPONENT = 0.25
_VALUE_EXPONENT = 0.5
_MIXING_EXPONENT = 6
_HSV_GAIN_LIMIT = 3.0


def _transformed_srgb(lab: Lab) -> SRGB:
    """Preserve hue and bound saturation and value gain near neutral and dark colors."""
    rgb = lab_to_srgb(lab)
    if not all(math.isfinite(channel) for channel in rgb):
        raise ValueError("Lab coordinates exceed the numerical range for sRGB")
    hue, saturation, value = rgb_to_hsv(*rgb)
    saturation = min(saturation**_SATURATION_EXPONENT, _HSV_GAIN_LIMIT * saturation)
    value = min(value**_VALUE_EXPONENT, _HSV_GAIN_LIMIT * value)
    return hsv_to_rgb(hue, saturation, value)


def _linear_rgb_roots(lab: Lab) -> SRGB:
    red, green, blue = eotf_sRGB(_transformed_srgb(lab))
    power = 1 / _MIXING_EXPONENT
    return float(red) ** power, float(green) ** power, float(blue) ** power


def _transformed_lab(lab: Lab) -> Lab:
    return srgb_to_lab(_transformed_srgb(lab))


class _ScannerMixingModel:
    """Apply trial optical weighting to TD1S readings.

    TD is the distance to 5% transmission along an assumed optical path.
    An active slot with unknown TD uses the original color-only prediction.
    """

    def __init__(self, td_mm: Sequence[float | None], *, cross_band_fraction: float):
        if any(
            td is not None
            and (type(td) not in (int, float) or not math.isfinite(td) or td < 0)
            for td in td_mm
        ):
            raise ValueError("TD must be finite and nonnegative, or unknown")
        self._transmission = tuple(
            None
            if td is None
            else 0.0
            if td == 0
            else math.exp(math.log(0.05) * _EFFECTIVE_PATH_MM / td)
            for td in td_mm
        )
        self._cross_band_fraction = cross_band_fraction
        self._baseline = YuleNielsenMixingModel()

    def _recipe_transmissions(
        self, indices: Sequence[int], ratios: Sequence[float]
    ) -> list[float | None]:
        if len(indices) != len(ratios) or any(
            type(index) is not int or not 0 <= index < len(self._transmission)
            for index in indices
        ):
            raise ValueError(
                "Supply valid physical slot indices for the selected colors"
            )
        if any(
            type(ratio) not in (int, float) or not math.isfinite(ratio) or ratio < 0
            for ratio in ratios
        ):
            raise ValueError("ratios must be finite and nonnegative")
        if not any(ratios):
            raise ValueError("at least one ratio must be positive")
        return [
            self._transmission[index] if ratio else 0.0
            for index, ratio in zip(indices, ratios, strict=True)
        ]

    def source(self, indices: Sequence[int], ratios: Sequence[float]) -> str:
        if None in self._recipe_transmissions(indices, ratios):
            return "color-only-missing-td"
        return "td1s-sidewall"

    def predict_recipe(
        self, selected: list[Lab], indices: Sequence[int], ratios: list[float]
    ) -> Lab:
        if len(selected) != len(indices):
            raise ValueError(
                "Supply valid physical slot indices for the selected colors"
            )
        transmission = self._recipe_transmissions(indices, ratios)
        if None in transmission:
            return self._baseline.predict(selected, ratios)

        weights = _normalized_weights(selected, ratios)
        average = math.sumprod(weights, transmission)
        # The transfer changes only the optical weights. Recipe shares stay physical.
        active_pairs = [
            (Lab(*lab), weight * (1 + self._cross_band_fraction * (average - t)))
            for lab, weight, t in zip(selected, weights, transmission, strict=True)
            if weight > 0
        ]
        active, optical_weights = zip(*active_pairs, strict=True)
        return self._mix(active, optical_weights)

    def _mix(self, selected: tuple[Lab, ...], weights: tuple[float, ...]) -> Lab:
        raise NotImplementedError


class ScannerSidewallMixingModel(_ScannerMixingModel):
    """Use a shared color transform and TD-weighted Yule–Nielsen mixing."""

    def __init__(self, td_mm: Sequence[float | None]):
        super().__init__(td_mm, cross_band_fraction=1.0)
        self._linear_rgb_roots = lru_cache(maxsize=128)(_linear_rgb_roots)

    def _mix(self, selected: tuple[Lab, ...], weights: tuple[float, ...]) -> Lab:
        roots = [self._linear_rgb_roots(lab) for lab in selected]
        red, green, blue = (
            min(1.0, math.sumprod(channel, weights) ** _MIXING_EXPONENT)
            for channel in zip(*roots, strict=True)
        )
        return linear_srgb_to_lab((red, green, blue))


class ScannerSidewallLayerModel(_ScannerMixingModel):
    """Apply the Prusa layer corrections to scanner estimates and optical weights."""

    def __init__(self, td_mm: Sequence[float | None]):
        super().__init__(td_mm, cross_band_fraction=0.5)
        self._transformed_lab = lru_cache(maxsize=128)(_transformed_lab)
        self._layer_model = PrusaLayerMixingModel()

    def _mix(self, selected: tuple[Lab, ...], weights: tuple[float, ...]) -> Lab:
        transformed = [self._transformed_lab(lab) for lab in selected]
        return self._layer_model.predict(transformed, list(weights))
