"""Host-side device corrections, independent of scanner transport and print recipes."""

import hashlib
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from statistics import mean
from typing import Literal

from colour.models import eotf_inverse_sRGB, eotf_sRGB
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .calibration import TD, RGBHex
from .colors import delta_e_2000, hex_to_lab, hex_to_srgb, srgb_to_hex
from .measurements import Label, Measurement


def _check_profile_size(profile):
    # Reserve half the ledger's raw-data budget for samples and capture context.
    if (
        len(json.dumps(profile, allow_nan=False, separators=(",", ":")).encode())
        > 32768
    ):
        raise ValueError(
            "Calibration profile exceeds 32 KiB; shorten reference labels or notes"
        )


class ReferenceSample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: Label
    role: Literal["fit", "validation"] = "fit"
    observed_hex: RGBHex
    observed_td_mm: TD
    reference_hex: RGBHex | None = None
    reference_td_mm: TD | None = None


class DeviceCalibrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    name: Label
    device_id: Label
    device_setup: Label
    reference_source: Label
    color: StrictBool = True
    td: StrictBool = False
    samples: tuple[ReferenceSample, ...] = Field(min_length=3, max_length=24)

    @model_validator(mode="after")
    def references(self):
        if not self.color and not self.td:
            raise ValueError("Choose color, TD, or both")
        if len({s.label for s in self.samples}) != len(self.samples):
            raise ValueError("Give every reference sample a distinct label")
        if sum(s.role == "fit" for s in self.samples) < (3 if self.color else 2):
            raise ValueError(
                "Use at least three color fit samples or two TD fit samples"
            )
        if not any(s.role == "validation" for s in self.samples):
            raise ValueError("Reserve a separate sample for validation")
        for sample in self.samples:
            if self.color and sample.reference_hex is None:
                raise ValueError("Every sample needs a reference color")
            if self.td and sample.reference_td_mm is None:
                raise ValueError("Every sample needs a reference TD")
        fit = [s for s in self.samples if s.role == "fit"]
        if self.color and len({s.observed_hex for s in fit}) < 3:
            raise ValueError(
                "Color references need three distinct device colors spanning a wider range"
            )

        def observation(sample):
            return (
                sample.observed_hex if self.color else None,
                sample.observed_td_mm if self.td else None,
            )

        fitted = {observation(s) for s in fit}
        if any(
            observation(s) in fitted for s in self.samples if s.role == "validation"
        ):
            raise ValueError("Validation must not reuse a fit observation")
        return self


def _linear(color):
    return [float(v) for v in eotf_sRGB(hex_to_srgb(color))]


def _fit(xs, ys, minimum_span):
    if max(xs) - min(xs) < minimum_span:
        raise ValueError("References need a wider range in each fitted channel")
    xmean, ymean = mean(xs), mean(ys)
    gain = sum((x - xmean) * (y - ymean) for x, y in zip(xs, ys)) / sum(
        (x - xmean) ** 2 for x in xs
    )
    offset = ymean - gain * xmean
    if not 0.25 <= gain <= 4:
        raise ValueError("Correction gain is outside 0.25–4; check reference samples")
    return {"gain": gain, "offset": offset, "minimum": min(xs), "maximum": max(xs)}


def _fit_rgb(xs, ys):
    channel = _fit(xs, ys, 0.05)
    low, high = min(xs), max(xs)
    # Include boundary solutions so byte quantization near black/white does not
    # produce a transform outside sRGB over the fitted interval.
    lower_gain = sum((x - low) * y for x, y in zip(xs, ys)) / sum(
        (x - low) ** 2 for x in xs
    )
    upper_gain = sum((high - x) * (1 - y) for x, y in zip(xs, ys)) / sum(
        (high - x) ** 2 for x in xs
    )
    candidates = [
        (channel["gain"], channel["offset"]),
        (lower_gain, -lower_gain * low),
        (upper_gain, 1 - upper_gain * high),
        (1 / (high - low), -low / (high - low)),
    ]
    feasible = [
        (g, o)
        for g, o in candidates
        if 0.25 <= g <= 4 and g * low + o >= -1e-9 and g * high + o <= 1 + 1e-9
    ]
    if not feasible:
        raise ValueError("References cannot support a bounded color correction")
    gain, offset = min(
        feasible,
        key=lambda pair: sum((pair[0] * x + pair[1] - y) ** 2 for x, y in zip(xs, ys)),
    )
    return {**channel, "gain": gain, "offset": offset}


def _correct(value, channel):
    if not channel["minimum"] - 1e-9 <= value <= channel["maximum"] + 1e-9:
        raise ValueError(
            "Reading is outside the fitted reference range; capture without this profile"
        )
    return value * channel["gain"] + channel["offset"]


def corrected_values(color, td, coefficients):
    if channels := coefficients.get("rgb"):
        linear = [_correct(v, ch) for v, ch in zip(_linear(color), channels)]
        if any(v < -1e-9 or v > 1 + 1e-9 for v in linear):
            raise ValueError(
                "Color correction exceeds sRGB range; capture without this profile"
            )
        color = srgb_to_hex(
            tuple(
                float(v) for v in eotf_inverse_sRGB([min(1, max(0, v)) for v in linear])
            )
        )
    if channel := coefficients.get("td"):
        td = _correct(td, channel)
        if not 0 <= td <= 10_000:
            raise ValueError("TD correction exceeds the measurement range")
    return color, td


def build_profile(body: DeviceCalibrationInput, *, simulated: bool) -> dict:
    fit = [s for s in body.samples if s.role == "fit"]
    coefficients = {}
    if body.color:
        observed = [_linear(s.observed_hex) for s in fit]
        references = [_linear(s.reference_hex) for s in fit]
        coefficients["rgb"] = [
            _fit_rgb([v[i] for v in observed], [v[i] for v in references])
            for i in range(3)
        ]
    if body.td:
        coefficients["td"] = _fit(
            [s.observed_td_mm for s in fit], [s.reference_td_mm for s in fit], 0.1
        )
    evaluation = []
    for sample in body.samples:
        color, td = corrected_values(
            sample.observed_hex, sample.observed_td_mm, coefficients
        )
        evaluation.append(
            {
                "label": sample.label,
                "role": sample.role,
                "corrected_hex": color,
                "corrected_td_mm": td,
                "before_delta_e": delta_e_2000(
                    hex_to_lab(sample.observed_hex), hex_to_lab(sample.reference_hex)
                )
                if body.color
                else None,
                "after_delta_e": delta_e_2000(
                    hex_to_lab(color), hex_to_lab(sample.reference_hex)
                )
                if body.color
                else None,
                "before_td_error_mm": abs(
                    sample.observed_td_mm - sample.reference_td_mm
                )
                if body.td
                else None,
                "after_td_error_mm": abs(td - sample.reference_td_mm)
                if body.td
                else None,
            }
        )
    validation = [r for r in evaluation if r["role"] == "validation"]
    eligible = all(
        mean(r[after] for r in validation) <= mean(r[before] for r in validation) + 1e-6
        for enabled, before, after in [
            (body.color, "before_delta_e", "after_delta_e"),
            (body.td, "before_td_error_mm", "after_td_error_mm"),
        ]
        if enabled
    )
    profile = {
        "input": body.model_dump(mode="json"),
        "simulated": simulated,
        "method": "linear-srgb-channel-affine-and-td-affine-v1",
        "coefficients": coefficients,
        "evaluation": evaluation,
        "eligible": eligible,
    }
    profile["id"] = hashlib.sha256(
        json.dumps(profile, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    _check_profile_size(profile)
    return profile


def apply_profile(result: dict, profile: dict) -> dict:
    """Correct the aggregate once; retain device output and profile with the reading."""
    _check_profile_size(profile)
    if "device_calibration" in result.get("raw_data", {}):
        raise ValueError("This reading already has a host correction")
    if (
        result["device"] != profile["input"]["device_id"]
        or bool(result["raw_data"]["simulated"]) != profile["simulated"]
    ):
        raise ValueError("Calibration belongs to a different device or simulation mode")
    output = deepcopy(result)
    output["hex"], output["td_mm"] = corrected_values(
        result["hex"], result["td_mm"], profile["coefficients"]
    )
    output["raw_data"]["device_calibration"] = deepcopy(profile)
    output["raw_data"]["device_reported"] = {
        "hex": result["hex"],
        "td_mm": result["td_mm"],
        "stability": result["stability"],
    }
    Measurement.bound_raw_data(output["raw_data"])
    return output


class DeviceCalibrationStore:
    """Immutable profiles in a private SQLite sidecar; reads create no files."""

    def __init__(self, db_path: Path):
        self.path = db_path.with_name(db_path.name + ".device-calibration.sqlite3")

    def list(self):
        if not self.path.exists():
            return []
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as connection:
            return [
                json.loads(row[0])
                for row in connection.execute(
                    "SELECT body FROM profiles ORDER BY rowid DESC LIMIT 100"
                )
            ]

    def get(self, identifier):
        return next((p for p in self.list() if p["id"] == identifier), None)

    def save(self, profile):
        _check_profile_size(profile)
        if not profile["eligible"]:
            raise ValueError(
                "Validation error increased; revise references before saving"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, body TEXT NOT NULL)"
            )
            connection.execute("BEGIN IMMEDIATE")
            if (
                connection.execute("SELECT count(*) FROM profiles").fetchone()[0] >= 100
                and not connection.execute(
                    "SELECT 1 FROM profiles WHERE id=?", (profile["id"],)
                ).fetchone()
            ):
                raise ValueError("The 100-profile storage limit has been reached")
            connection.execute(
                "INSERT OR IGNORE INTO profiles VALUES (?, ?)",
                (profile["id"], json.dumps(profile, allow_nan=False)),
            )
