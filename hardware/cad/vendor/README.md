# Vendor board models

Run `./fetch.sh` to download them. They are not committed, because of their
licences and size.

| File | Source | Licence |
|---|---|---|
| `qtpy-rp2040.step` | adafruit/Adafruit_CAD_Parts, 4900 QTPy RP2040 | MIT |
| `adafruit-opt4048.step` | adafruit/Adafruit_CAD_Parts, 6335 OPT4048 | MIT |
| `sparkfun-as7343.*` | sparkfun/SparkFun_Spectral_Sensor_Breakout_AS7343_Qwiic | CC BY-SA 4.0 |

Facts taken from them (millimetres, board top face up):

| Board | Size | Mount holes | Sensor | Tallest part under the board |
|---|---|---|---|---|
| Adafruit OPT4048 | 25.40 × 17.78 × 1.57 | Ø2.5 at 2.54 from each corner | board centre, top 0.60 above PCB | STEMMA QT, 2.96 |
| SparkFun AS7343 | 25.40 × 25.40 × 1.51 | Ø3.1 at 2.54 from each corner (20.32 square) | board centre, top 1.19 above PCB | Qwiic, 3.04 |
| QT Py RP2040 | 17.78 × 20.70 × 1.57 | none (castellated) | — | USB-C 2.96 |

AS7343 board: white LED D2 is 3.2 mm from the sensor (cut JP3 "WLED" to
disable). Red power LED D1 is disabled by cutting JP1 "LED".
