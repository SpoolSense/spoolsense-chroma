"""Justin Hayes's polynomial pigment mixer used in Bambu and Orca previews.

The coefficients and their MIT notice ship beside this module. See
docs/color-prediction.md for the pinned upstream implementation and benchmarks.
"""

import json
from functools import lru_cache
from importlib.resources import files

import numpy as np

from .colors import Lab, hex_to_lab, lab_to_hex
from .mixing import _normalized_weights


@lru_cache(maxsize=1)
def _parameters() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    source = files(__package__).joinpath("rahb-polymixer.json")
    data = json.loads(source.read_bytes())
    return (
        np.asarray(data["powers"]),
        np.asarray(data["coef"]),
        np.asarray(data["intercept"]),
    )


def _mix_pair(first: bytes, second: bytes, fraction: float) -> bytes:
    # The slicer passes a float ratio to the double-precision polynomial.
    fraction = float(np.float32(fraction))
    if fraction <= 0:
        return first
    if fraction >= 1:
        return second
    powers, coefficients, intercept = _parameters()
    x = np.array([*first, *second, fraction])
    square = x * x
    cube = square * x
    by_exponent = np.stack((np.ones_like(x), x, square, cube, cube * x))
    features = by_exponent[powers, np.arange(7)].prod(axis=1)
    # Accumulate terms in source order before truncating to an RGB byte.
    terms = np.vstack((intercept, features[:, None] * coefficients))
    rgb = np.cumsum(terms, axis=0)[-1]
    return rgb.clip(0, 255).astype(np.uint8).tobytes()


class RahbMixingModel:
    """Predict the polynomial fallback with byte-quantized, ordered blending."""

    def __init__(self):
        self._to_hex = lru_cache(maxsize=128)(lab_to_hex)
        self._mix_pair = lru_cache(maxsize=2048)(_mix_pair)
        self._to_lab = lru_cache(maxsize=2048)(hex_to_lab)

    def predict(self, filaments: list[Lab], ratios: list[float]) -> Lab:
        weights = _normalized_weights(filaments, ratios)
        active = [(Lab(*lab), w) for lab, w in zip(filaments, weights) if w > 0]
        first, total = active[0]
        if len(active) == 1:
            return first
        mixed = bytes.fromhex(self._to_hex(first)[1:])
        for lab, weight in active[1:]:
            total += weight
            color = bytes.fromhex(self._to_hex(lab)[1:])
            mixed = self._mix_pair(mixed, color, weight / total)
        return self._to_lab(mixed.hex())
