# Licensing and bundled material

The application and original demo/test models are GPL-3.0-only. The root
`LICENSE` contains the complete terms and is included in built distributions.

The layer-model implementation in `mixing.py` is adapted from Prusa Research's
MIT-licensed [prusa-fdm-mixer](https://github.com/prusa3d/prusa-fdm-mixer).
Its copyright and complete permission notice are preserved in
`src/spoolsense_chroma/prusa-fdm-mixer-LICENSE.txt`, included in the Python package.
See [prediction research](color-prediction.md) for the pinned source and the
difference between the optical baseline and the optional Prusa correction.

The optional `rahb_mixing.py` model uses Justin Hayes's polynomial
coefficients from FilamentMixer, bundled in `rahb-polymixer.json`. Its MIT
notice is included in the package. [Packaged notice](../src/spoolsense_chroma/rahb-filament-mixer-LICENSE.txt),
[pinned model source](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/libslic3r/FilamentMixerModel.hpp).

The optional scanner extra pins MIT-licensed [biqu-td1s 1.0.0](https://github.com/j-mak/biqu-td1s)
and BSD-3-Clause-licensed [pyserial 3.5](https://github.com/pyserial/pyserial).
The upstream notices are included in
[`biqu-td1s-LICENSE.txt`](../src/spoolsense_chroma/biqu-td1s-LICENSE.txt) and
[`pyserial-LICENSE.txt`](../src/spoolsense_chroma/pyserial-LICENSE.txt), both bundled
in the Python package. Other installed dependencies retain their own notices. See [scanner setup](scanner.md) for protocol and verification limits.

Open Filament Database's MIT notice is preserved in
`docs/open-filament-database-LICENSE.txt` and the served static assets. The app
also credits filamentcolors.xyz in the catalogue picker and README. Catalogue
snapshots are downloaded at runtime and are not part of source distributions.

The locked runtime dependencies report permissive MIT, BSD, Apache-2.0, PSF,
CC0 and zlib licenses, with certifi's certificate bundle under MPL-2.0.
Those packages retain their own licenses and copyright notices in installed
distribution metadata. This project does not relicense those components.
The container installs the locked packages without removing their notices.

Slicer binaries and stock printer profiles are not distributed with this
repository or container. Bambu export uses profiles supplied by the operator.
No MakerWorld, Grinch or other third-party model geometry is bundled. The
`examples/color-test` reference and legacy rocket fixture are original project assets.

For source/wheel/container redistribution, retain this notice, the GPL license,
the Prusa and FilamentMixer MIT notices, the OFD notice and the dependency notices. Provide
corresponding application source when distributing a binary/container under GPL.
