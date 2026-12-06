"""Conversions between D65/2° CIELAB, encoded sRGB (0–1), and 8-bit hex."""

import math
import re
from typing import NamedTuple

import colour


class Lab(NamedTuple):
    """D65/2° CIELAB coordinates for a reflective swatch, in L*, a*, b* order."""

    l: float
    a: float
    b: float


type SRGB = tuple[float, float, float]

# Derive both transforms from the same primaries to preserve neutral grays.
_SRGB = colour.RGB_COLOURSPACES["sRGB"].copy()
_SRGB.use_derived_transformation_matrices()


def validate_lab(lab: Lab) -> None:
    if len(lab) != 3 or not all(math.isfinite(value) for value in lab):
        raise ValueError("Lab requires three finite coordinates")
    if not 0 <= lab[0] <= 100:
        raise ValueError("Lab lightness must be between 0 and 100")


def _validate_srgb(rgb: SRGB) -> None:
    if len(rgb) != 3 or not all(0 <= channel <= 1 for channel in rgb):
        raise ValueError("sRGB requires three channels between 0 and 1")


def srgb_to_lab(rgb: SRGB) -> Lab:
    """Decode the sRGB transfer function and use the sRGB D65 white point."""
    _validate_srgb(rgb)
    xyz = colour.RGB_to_XYZ(rgb, _SRGB, apply_cctf_decoding=True)
    return Lab(*map(float, colour.XYZ_to_Lab(xyz, _SRGB.whitepoint)))


def linear_srgb_to_lab(rgb: SRGB) -> Lab:
    """Convert linear-light sRGB channels in [0, 1] to D65/2° Lab."""
    _validate_srgb(rgb)
    # Linear-light sRGB and these Lab values use the same D65 white point.
    xyz = _SRGB.matrix_RGB_to_XYZ @ rgb
    return Lab(*map(float, colour.XYZ_to_Lab(xyz, _SRGB.whitepoint)))


def lab_to_srgb(lab: Lab) -> SRGB:
    """Encode Lab for display, clipping out-of-gamut channels to [0, 1]."""
    validate_lab(lab)
    xyz = colour.Lab_to_XYZ(lab, _SRGB.whitepoint)
    rgb = colour.XYZ_to_RGB(xyz, _SRGB, apply_cctf_encoding=True)
    r, g, b = rgb.clip(0, 1)
    return float(r), float(g), float(b)


def hex_to_srgb(value: str) -> SRGB:
    """Parse six hexadecimal digits with an optional leading '#'."""
    if not re.fullmatch(r"#?[0-9A-Fa-f]{6}", value):
        raise ValueError("expected a six-digit RGB hex color")
    r, g, b = bytes.fromhex(value.removeprefix("#"))
    return r / 255, g / 255, b / 255


def srgb_to_hex(rgb: SRGB) -> str:
    """Round each sRGB channel to the nearest byte and return uppercase #RRGGBB."""
    _validate_srgb(rgb)
    return "#" + bytes(math.floor(channel * 255 + 0.5) for channel in rgb).hex().upper()


def hex_to_lab(value: str) -> Lab:
    return srgb_to_lab(hex_to_srgb(value))


def lab_to_hex(lab: Lab) -> str:
    return srgb_to_hex(lab_to_srgb(lab))


def delta_e_2000(first: Lab, second: Lab) -> float:
    """CIEDE2000 difference in measured Lab space with unit parametric factors."""
    validate_lab(first)
    validate_lab(second)
    return float(colour.difference.delta_E_CIE2000(first, second))
