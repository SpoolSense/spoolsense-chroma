# Development

## Run from a checkout

Run Chroma from a local checkout with [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked --python 3.12
uv run spoolsense-chroma
```

## Checks

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --python 3.12 --extra scanner --extra rfid
uv run --no-sync ruff check .
uv run --no-sync pytest
```

The GitHub Actions workflow runs Python checks on Linux and Windows, a Windows
installer smoke test, and browser suites on an isolated test server. The [workbench test](../tests/browser/workbench.cjs) checks palette
editing, downloads, swatch selection and a narrow viewport; its header gives
the invocation and browser prerequisites. The [device correction test](../tests/browser/device-calibration.cjs)
uses an isolated database and simulated scanner to exercise profile creation,
approval and retention of original readings.

## Python API

```python
from spoolsense_chroma.colors import Lab, delta_e_2000, hex_to_lab, lab_to_hex
from spoolsense_chroma.mixing import NaiveLabMixingModel
from spoolsense_chroma.storage import ColorStore, FilamentColor

target = hex_to_lab("#808080")
prediction = NaiveLabMixingModel().predict(
    [Lab(0, 0, 0), Lab(100, 0, 0)], [1, 1]
)
print(lab_to_hex(prediction), delta_e_2000(target, prediction))

with ColorStore("colors.sqlite3") as store:
    store.save_manual(FilamentColor("Example brand", "Grey", "PLA", target, "#808080"))
    print(store.entries())
```

Conversions use D65/2° Lab and encoded sRGB channels in the range 0–1. Display
conversion clips out-of-gamut channels; color differences use the original Lab.
The baseline averages Lab values and is intended for tests, not printed-color
accuracy. Relative recipe weights can be fractions, percentages or other
nonnegative amounts with a positive total.

`ColorStore.upsert_synced` stores a normalized color, raw API JSON and a UTC
fetch timestamp. `save_manual(..., source_id=...)` replaces the entire effective
record for an existing source ID; future syncs leave that override intact.
Deleting the manual entry reveals the latest source record. Manual entries
without a source ID are independent. Missing measured Lab remains `None`;
hex-derived Lab must not be represented as a measurement. Optional transmission
distance is stored with manual entries. See [API research](filamentcolors-api.md)
for upstream fields and limitations.

## Reference fixtures

The test suite generates portable 3MF files, the default color reference and a
legacy rocket fixture for geometry regression tests.
Original and converted Grinch files can be checked locally but are not tracked.
Confirm redistribution rights before adding third-party models. Tests of the
reader and recipe solver do not establish printed-color accuracy.
