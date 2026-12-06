# Universal color reference

`chroma-color-reference.3mf` is the default 16-color model, distributed under
the project's GPL-3.0-only license. `color-key.txt` and `color-key.json` list
its numbered targets. Gray is number 12. Black and white use #000000 and
#FFFFFF; all targets are independent of any filament brand or slot assignment.
No third-party model geometry or printer presets are included.

The towers form a 4 × 4 grid on one 80 × 80 × 1.2 mm white base, with raised
black numbers. Each tower is 6 mm high; overall height is 7.2 mm.
The legacy `chroma-cmykw-test-rack.3mf` filename contains the same updated model.

Upload the model to Chroma and convert it with your actual physical palette.
Inspect the upright faces after printing; the top surface alone does not show
the alternating sublayers. This custom screening model is not a certified color
standard and has not yet been physically validated. See
[design rationale and use](../../docs/color-reference.md).

Regenerate the source archive and keys with
`.venv/bin/python tools/generate_reference.py`.
