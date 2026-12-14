# LED research: which white LED lights the samples

Date: 2026-12-08. Status: **open, Shane picks the LED before buying.**

## Question

The design (section 5.2) picked the Nichia 519A R9080 5000 K. Before buying,
Shane asked: what light do other people use when they measure color with the
OPT4048 or the AS7343, and is there a better LED?

## The problem with normal white LEDs

A normal white LED is a blue chip (about 450 nm) under a yellow phosphor. It
gives almost no light from 400 to 420 nm (the "violet gap"), and it has a sharp
blue peak and a dip near 480 nm. Patents for LED color meters say this directly:
a white LED "has no intensity in the range of 400 to 420 nm" (US 8502980), and
makers add a violet LED to fill it (US 8345230).

- **OPT4048:** small effect. The CIE curves are low in 400–420 nm.
- **AS7343:** larger effect. Its violet channels (about 405 and 425 nm) get weak
  signals, so the spectral fit is less sure for violet and blue colors.

A **violet-chip** ("violet-pumped") LED starts from a violet chip and uses
red, green and blue phosphors. It has no violet gap and a smoother spectrum.

## What others use

| Who | Light source | Notes |
|---|---|---|
| ams OSRAM AS7341 reflection eval kit (0°/45°) | Yuji YJ-VTC-2835-G01-65, violet-chip, CRI 98 typ / 95 min | The sensor maker's own choice. Guide UG000400. The LED in the AS7343 kit was not confirmed. |
| AS7343 EVK REFLECTION (ams) | LEDs pre-fitted, 0°/45° adapter | About $410–450. Not for us. |
| Nix Mini 2 / 3 (45°:0°) | 2× high-CRI broad-spectrum white | Same type as the 519A |
| Nix Pro 2 (45°/0°) | 2× 5000 K + 2× 6500 K high-CRI white | |
| Nix Spectro 2 (45°:0°) | white + violet + UV LEDs | The better model fills the violet gap |
| Datacolor ColorReader Pro (45°/0°) | 8 high-CRI white LEDs | |
| DIY AS7265x colorimeter | 5700 K white + 405 nm + 875 nm LEDs | |
| TI E2E forum, OPT4048 | plain white LED on paper | Needs a per-unit correction matrix |

No hobby project was found that measures color well with the OPT4048 or the
AS7343. Most point the sensor at a plain white LED and fight the calibration.

**Result:** the 519A is the normal choice for low-cost meters. The better meters
fix the violet gap with a violet-chip LED or an added violet LED.

## Violet-chip LEDs: can we buy a few? (checked 2026-12-08)

| LED | CRI | Buy 1–10? | Notes |
|---|---|---|---|
| Seoul SunLike 3030, **4000 K**, `S1S0-3030409503-0000003S-00001` | 95 | **Yes, Digi-Key, $0.76, 6,691 in stock** | Best option found |
| Seoul SunLike 3030, 2700 / 3000 / 3500 K | 95 | Yes, Digi-Key, $0.76 | Too warm |
| Seoul SunLike 3030, 5000 K, `S1S0-3030509503-0000003S-00001` | 95 | No: obsolete, reel of 4,500 only | |
| Seoul SunLike 3030, 5700 / 6500 K | 95 | No: discontinued | |
| Seoul SunLike COB 5000 K, `S4SM-0661509736-0A600H3S-00001` | 97 | Yes, Digi-Key, $6.09 | Needs about 36 V. USB gives 5 V. Needs a boost board. Not recommended. |
| Bridgelux Thrive 5000 K (`BXEN-50S-11M-3C-00-0-0` and others) | 95–97 | No: reel of 170,000 | |
| Yuji VTC 2835 / 2835X G02 | 98 | No: reel of 4,000 ($680), or a 5 m strip ($179) | |
| Nichia Optisolis | 98 | No: made to order, 6–12 weeks; not at Digi-Key or Mouser | |

Seoul stopped some SunLike bins in 2025 (EOL notice EOL_20250311_R02) and named
newer bins as replacements. Check "Active" on the Digi-Key page before buying.

Mouser does not list SunLike or Nichia (searched 2026-12-08).

## Recommendation

**Buy both and test both** (my pick, Shane to confirm):

- 5× SunLike 3030 4000 K (`S1S0-3030409503-0000003S-00001`), about $4.
- 3–4× Nichia 519A R9080 5000 K on a 20 mm star (the design's pick).
- Both sit on a 20 mm star, so **the head fits both. No CAD change.**
- Test all four sensor and LED pairs. The results pick the pair (design
  section 11, test 10), because the LED can change which sensor wins.

Why 4000 K is acceptable: the white PTFE reference and the chart calibration
correct most of the color-temperature difference. The cost is a little less
blue light (more noise in the blue channels) and a source further from D65.

Fallback: 519A only (no soldering, keeps the violet gap).

## What SunLike needs

- **It is a bare chip** (3.0 × 3.0 mm, pads under the chip). It must be soldered
  to a 20 mm star board for 3030 LEDs. A normal soldering iron cannot reach the
  pads. This breaks the design rule "no bare SMD" (5.2). Shane accepted a hot
  plate for this (2026-12-08), pending the final LED pick.
- **Tools:** a mini reflow hot plate (about 10 × 10 cm, about $25–40) and
  low-temperature solder paste **Sn42Bi58** (melts at 138 °C, about $10).
- **Steps:** paste on each star pad → place the LED (match the + mark) → star on
  the cold plate → set about 170 °C → when the paste turns shiny, turn off →
  let it cool before you touch it.
- **Current:** SunLike 3030 is rated 65 mA (test) and 150 mA (max). The 519A
  runs 100–350 mA. Each LED type needs its own resistor value in the driver.
  Size the driver for 65–100 mA with SunLike.
- **MEASURE:** star board size and the SunLike height on the star. The head
  seats the star face at `L_led` from the sample. The CAD draws the 519A on top
  (dome Ø3.1, 2.35 mm tall). SunLike is lower and flat, so its light comes from
  about 1–2 mm further away. **No CAD rule checks this:** the rules use `L_led`
  and the beam radii, not the LED height. Expect a slightly smaller, dimmer lit
  spot. Check the lit spot and the signal level with the real LED (tests 1 and 5).

## UV and violet add-on LEDs (decided: not now)

- A **violet (405 nm)** LED would fill the 519A's gap for the AS7343.
- A **UV (365 nm)** LED makes fluorescent ("neon") filaments and brightened
  whites glow, as daylight does. It is an eye hazard and must only light when
  the head is on a sample.
- Either one is an **extra** LED beside the two white LEDs, with its own bore,
  transistor and QT Py pin. A UV LED cannot measure color alone.
- **Shane's decision (2026-12-08):** focus on the white LED. No UV now. Add a
  neon tile and a bright-white tile to the tests, so the need shows early.

## Sources

- ams AS7341 eval kit guide UG000400 (Yuji LED, 0°/45°): https://www.mouser.com/datasheet/2/588/AS7341_UG000400_5_00-1956070.pdf
- AS7343 user guide UG001009: https://www.mouser.com/datasheet/2/588/AS7343_UG001009_1_02-2932187.pdf
- AS7343 EVK REFLECTION: https://www.digikey.com.au/en/products/detail/ams-osram-usa-inc/AS7343-EVK-REFLECTION/17840472
- Yuji VTC 2835 G01 datasheet: https://cdn.shopify.com/s/files/1/0344/6401/files/YJWJ004-0.0.0_YJ-VTC-2835-G01.pdf
- Yuji VTC SMD store: https://store.yujiintl.com/collections/vtc-led-smds
- Nix Pro 2 spec sheet: https://www.nixsensor.com/wp-content/uploads/2022/04/Nix_Pro-2_Spec-Sheet_v1-3.pdf
- Nix Mini 2 spec sheet: https://www.nixsensor.com/wp-content/uploads/2022/04/Nix_Mini-2_Spec-Sheet_v1-2.pdf
- Nix Spectro 2 spec sheet: https://www.nixsensor.com/wp-content/uploads/2023/11/Nix-Spectro-2_5mm_Spec-Sheet_v3-2.pdf
- Datacolor ColorReader Pro: https://www.adorama.com/datacolor-colorreaderpro-color-matching-calibration-tool/p/icvrp100
- DIY AS7265x colorimeter: https://how2electronics.com/diy-colorimeter-using-as7265x-spectroscopy-sensor-esp32/
- TI E2E, OPT4048 calibration: https://e2e.ti.com/support/sensors-group/sensors/f/sensors-forum/1399370/opt4048-guidance-for-calibration
- Pimoroni forum, AS7343: https://forums.pimoroni.com/t/as7343-tinkering/25150?page=2
- Patent US 8502980: https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8502980
- Patent US 8345230: https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8345230
- SunLike 3030 datasheet: https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/6638/S1S0-3030.pdf
- Seoul EOL notice (2025): https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/8931/EOL_20250311_R02.pdf
- SunLike 4000 K on Digi-Key: https://www.digikey.com/en/products/result?keywords=S1S0-3030409503-0000003S-00001
