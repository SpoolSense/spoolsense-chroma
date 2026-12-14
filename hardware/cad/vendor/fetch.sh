#!/usr/bin/env bash
# Downloads the vendor board models used by the fixture CAD.
# The files are not committed (licences and size). Run from any folder.
set -euo pipefail
cd "$(dirname "$0")"
get() { # repo path out
  curl -fsSL "https://raw.githubusercontent.com/$1/HEAD/$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$2")" -o "$3"
  echo "got $3"
}
# Adafruit (MIT): https://github.com/adafruit/Adafruit_CAD_Parts
get adafruit/Adafruit_CAD_Parts "4900 QTPy RP2040/4900 QTPY-RP2040.step" qtpy-rp2040.step
get adafruit/Adafruit_CAD_Parts "6335 OPT4048 XYZ Color Sensor/6335 OPT4048 XYZ Color Sensor.step" adafruit-opt4048.step
# SparkFun (CC BY-SA 4.0): https://github.com/sparkfun/SparkFun_Spectral_Sensor_Breakout_AS7343_Qwiic
get sparkfun/SparkFun_Spectral_Sensor_Breakout_AS7343_Qwiic "Hardware/SparkFun_AS7343_Qwiic.step" sparkfun-as7343.step
get sparkfun/SparkFun_Spectral_Sensor_Breakout_AS7343_Qwiic "Hardware/SparkFun_AS7343_Qwiic.kicad_pcb" sparkfun-as7343.kicad_pcb
get sparkfun/SparkFun_Spectral_Sensor_Breakout_AS7343_Qwiic "docs/assets/board_files/SparkFun_AS7343_Qwiic-Dimensions.jpg" sparkfun-as7343-dimensions.jpg
