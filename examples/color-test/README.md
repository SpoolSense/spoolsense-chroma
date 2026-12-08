# Universal color reference

`chroma-color-reference.3mf` is the default 16-color model, distributed under
the project's GPL-3.0-only license. `color-key.txt` and `color-key.json` list
its numbered targets. Gray is number 12. Black and white use #000000 and
#FFFFFF; all targets are independent of any filament brand or slot assignment.
No third-party model geometry or printer presets are included.

The towers form a 4 × 4 grid on one 80 × 80 × 1.2 mm white base, with raised
black numbers. Each tower is 6 mm high; overall height is 7.2 mm.
The legacy `chroma-cmykw-test-rack.3mf` filename contains the same updated model.

The workbench loads this reference automatically. **Load color test** returns to
it after an upload; **Download reference 3MF** downloads the unconverted model.
For installation, follow [Start here](../../docs/start-here.md).

Convert the model with your actual physical palette in slot order.
Inspect the upright faces after printing; the top surface alone does not show
the alternating sublayers. This custom screening model is not a certified color
standard. Initial Bambu prints have been reviewed visually; controlled sidewall
measurements and validation across printers and spools remain outstanding. See
[design rationale and use](../../docs/color-reference.md).

From the repository root, regenerate the source archive and keys with
`uv run python tools/generate_reference.py`. The source colors, geometry and keys
come from `src/spoolsense_chroma/reference.py`; keep them together when updating.
**Download test swatches** is a separate workflow that exports already converted
recipes and their exact color key. Do not convert those swatches a second time.
