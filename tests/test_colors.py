import math

import pytest

from spoolsense_chroma.colors import (
    Lab,
    delta_e_2000,
    hex_to_lab,
    hex_to_srgb,
    lab_to_hex,
    lab_to_srgb,
    srgb_to_hex,
    srgb_to_lab,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("000000", Lab(0, 0, 0)),
        ("FFFFFF", Lab(100, 0, 0)),
        ("FF0000", Lab(53.2371, 80.0901, 67.2033)),
        ("00FF00", Lab(87.7355, -86.1816, 83.1866)),
        ("0000FF", Lab(32.3009, 79.1953, -107.8555)),
        ("808080", Lab(53.5850, 0, 0)),
    ],
)
def test_d65_reference_colors(value, expected):
    assert hex_to_lab(value) == pytest.approx(expected, abs=0.0001)
    assert lab_to_hex(expected) == "#" + value


@pytest.mark.parametrize("value", ["#010a0B", "123456", "FEff80", "0B0A09"])
def test_eight_bit_round_trip(value):
    assert lab_to_hex(hex_to_lab(value)) == "#" + value.lstrip("#").upper()


def test_display_conversion_clips_out_of_gamut_channels():
    r, g, b = lab_to_srgb(Lab(50, 160, 100))
    assert (r, g) == (1, 0)
    assert 0 <= b <= 1


def test_hex_rounds_normalized_channels_to_bytes():
    assert srgb_to_hex((1, 0.5, 0)) == "#FF8000"
    assert hex_to_srgb("#ff8000") == (1, 128 / 255, 0)


@pytest.mark.parametrize(
    "value", ["#FFF", "##000000", "#00000080", "#12345z", "abcd e"]
)
def test_invalid_hex(value):
    with pytest.raises(ValueError):
        hex_to_srgb(value)


@pytest.mark.parametrize("rgb", [(0, -0.1, 0), (1.01, 1, 1), (1, math.nan, 0), (1, 1)])
def test_invalid_srgb(rgb):
    with pytest.raises(ValueError):
        srgb_to_lab(rgb)
    with pytest.raises(ValueError):
        srgb_to_hex(rgb)


@pytest.mark.parametrize("lab", [Lab(101, 0, 0), Lab(-1, 2, 3), Lab(50, math.inf, 0)])
def test_invalid_lab(lab):
    with pytest.raises(ValueError):
        lab_to_srgb(lab)
    with pytest.raises(ValueError):
        delta_e_2000(Lab(50, 0, 0), lab)


# Sharma, Wu & Dalal (2005), supplementary CIEDE2000 data, DOI 10.1002/col.20070.
@pytest.mark.parametrize(
    ("first", "second", "distance"),
    [
        (Lab(50, 2.6772, -79.7751), Lab(50, 0, -82.7485), 2.0425),
        (Lab(50, 0, 0), Lab(50, -1, 2), 2.3669),
        (Lab(50, 2.49, -0.001), Lab(50, -2.49, 0.0011), 7.2195),
    ],
)
def test_ciede2000_reference_pairs(first, second, distance):
    assert delta_e_2000(first, second) == pytest.approx(distance, abs=0.00005)
    assert delta_e_2000(second, first) == pytest.approx(distance, abs=0.00005)
    assert delta_e_2000(first, first) == 0
