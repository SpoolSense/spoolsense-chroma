"""Compare a completed raw-filament capture with an optional reference."""

import math
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
)

from .colors import delta_e_2000, hex_to_lab, hex_to_srgb, srgb_to_hex
from .scanner import MAX_SAMPLES


def _normalize_hex(value: str) -> str:
    return srgb_to_hex(hex_to_srgb(value))


type RGBHex = Annotated[str, AfterValidator(_normalize_hex)]
# Match the scanner input bound. It is independent of metrological accuracy.
type TD = Annotated[StrictFloat, Field(ge=0, le=10_000, allow_inf_nan=False)]


class ReferenceInput(BaseModel):
    """A reference label and any values the operator has for that sample."""

    model_config = ConfigDict(extra="forbid")
    reference_hex: RGBHex | None = None
    reference_td_mm: TD | None = None
    reference_label: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None
    ) = None


class _Reading(BaseModel):
    hex: RGBHex
    td_mm: TD
    measured_at: AwareDatetime


class _RetainedSamples(BaseModel):
    simulated: StrictBool
    samples: list[_Reading] = Field(min_length=1, max_length=MAX_SAMPLES)


class _CaptureResult(_Reading):
    device: str = Field(min_length=1, max_length=512)
    sample_type: Literal["raw_filament"]
    sample_count: Annotated[StrictInt, Field(ge=1, le=MAX_SAMPLES)]
    stability: Literal["stable", "unstable", "unknown"]
    raw_data: _RetainedSamples


def reference_check(
    capture_result: dict,
    *,
    reference_hex: str | None = None,
    reference_td_mm: float | None = None,
    reference_label: str | None = None,
) -> dict:
    """Summarize repeatability and signed observed-minus-reference differences."""
    reference = ReferenceInput(
        reference_hex=reference_hex,
        reference_td_mm=reference_td_mm,
        reference_label=reference_label,
    )
    capture = _CaptureResult.model_validate(capture_result)
    samples = capture.raw_data.samples
    if len(samples) != capture.sample_count:
        raise ValueError("Capture count differs from the number of retained samples.")
    distances = [sample.td_mm for sample in samples]
    rgb = [bytes.fromhex(sample.hex[1:]) for sample in samples]
    channel_spans = [max(channel) - min(channel) for channel in zip(*rgb, strict=True)]

    warnings = [
        "Repeatability and reference differences do not establish calibration or measurement accuracy."
    ]
    if capture.raw_data.simulated:
        warnings.append("Simulated samples describe software behavior only.")
    if capture.stability == "unstable":
        warnings.append("The retained samples exceeded the capture stability criteria.")
    elif capture.stability == "unknown":
        warnings.append("Capture stability is unknown.")
    color_difference = None
    if reference.reference_hex is not None:
        color_difference = delta_e_2000(
            hex_to_lab(capture.hex), hex_to_lab(reference.reference_hex)
        )
        warnings.append(
            "Both Lab values for ΔE00 are derived from sRGB hex using D65/2°. "
            "An independent physical Lab comparison requires instrument measurements."
        )
    difference = percent = None
    if reference.reference_td_mm is not None:
        difference = capture.td_mm - reference.reference_td_mm
        if reference.reference_td_mm > 0:
            percent = 100 * difference / reference.reference_td_mm
            if not math.isfinite(percent):
                percent = None
                warnings.append("Relative TD difference exceeds the numeric range.")
        else:
            warnings.append("Relative TD difference is undefined for a zero reference.")

    return {
        "schema_version": 1,
        "simulated": capture.raw_data.simulated,
        "device": capture.device,
        "measured_at": capture.measured_at.isoformat(),
        "observed": {
            "hex": capture.hex,
            "td_mm": capture.td_mm,
            "sample_count": capture.sample_count,
            "stability": capture.stability,
        },
        "reference": {
            "label": reference.reference_label or None,
            "hex": reference.reference_hex,
            "td_mm": reference.reference_td_mm,
        },
        "samples": [sample.model_dump(mode="json") for sample in samples],
        "repeatability": {
            "rgb_max_channel_span": max(channel_spans),
            "td_min_mm": min(distances),
            "td_max_mm": max(distances),
            "td_span_mm": max(distances) - min(distances),
        },
        "comparison": {
            "delta_e_2000": color_difference,
            "lab_provenance": "derived" if color_difference is not None else None,
            "td_difference_mm": difference,
            "td_difference_percent": percent,
        },
        "warnings": warnings,
    }
