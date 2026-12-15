# SpoolSense Chroma

**Print more colors than you have spools.**

Chroma takes a multicolor 3MF, finds mixes of your loaded filaments to get close to
its colors, and gives you a new 3MF to slice. It's built for CMYK printing with
cyan, magenta, yellow and black, plus white (CMYKW). Add red, orange or other
colors to give your prints more options.

Keep your filament colors and measurements organized, arrange them to match
your printer's slots, and try a small color sample before printing the model.

It runs on your own computer and opens in your browser. It's free, and there's
no account to create.

![CMYK Benchy in Chroma, with the original model and estimated mixed colors side by side](docs/images/workbench.png)

CMYK Benchy by 3D Print Concepts, shown with Chroma's example CMYKW palette.
The converted colors are estimates.

**How does mixing work?** Your printer alternates thin layers of different
filaments, and your eye blends them into one color. Chroma works out which
filaments to use and how much of each.

**[Install it](#1-install-chroma)** · [What you need](#what-you-need) · [Help](#something-not-working)

## What you can do

- **See it before you print it.** Compare your original model with a preview of
  the mixed colors, side by side.
- **Use the filament you own.** Search thousands of filaments by brand and color,
  or pick a color yourself. Set up as many as 16 slots.
- **Test small first.** Download a small sample print of your colors before you
  commit to the full model.
- **Adjust any color.** Change a mix by hand and watch the preview update.
- **Measure and save your colors.** Use a TD1S to read filament color and
  transmission distance, or a Nix Mini 3 to measure printed coupons over USB.
  Keep those readings in your local filament library.
- **Connect your inventory.** Choose spools from
  [Spoolman](https://github.com/Donkie/Spoolman), load Klipper slots through
  [SpoolSense](https://spoolsense.org), or load Bambu AMS trays through Home
  Assistant. Optional RFID support helps identify a spool.
- **Find out which spool to buy next.** Chroma can suggest the extra filament
  that would help your model most.

## What you need

- A printer that can switch filaments, such as one with an AMS or a toolchanger
- Filaments suited to your printer and print settings
- A multicolor 3MF, or the test model that comes with Chroma
- One of these slicers:

| Slicer | Works with |
| --- | --- |
| **OrcaSlicer 2.5.3** | A portable project for your own printer and nozzle settings. Experimental: full slicing and printing still need testing. |
| **Bambu Studio 2.9.2.62** | Bambu P3C with a 0.4 mm nozzle. Standard Mac and Windows installations are detected. Other setups need the [stock profiles](docs/start-here.md#your-first-conversion) |

For other printers, the Orca export is the option to try. Check the imported
recipes and sliced preview, then print a small sample before a full model.

Multicolor printing can use PLA, PETG, ASA, ABS and other materials. Choose
compatible filaments and the appropriate print settings for the material.
**Chroma's current export limitation:** downloads use PLA presets and accept
PLA/PLA+ only. PETG, ASA and ABS export support still needs to be added.

You don't need a color scanner.

## Get started

### 1. Install Chroma

**Windows 11:** open **Windows PowerShell**, paste this and press Enter.

```powershell
$installer = Join-Path $env:TEMP 'chroma-install-windows.ps1'
Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/main/scripts/install-windows.ps1' -OutFile $installer
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
```

**Mac:** open **Terminal**, paste this and press Return.

```sh
chroma_installer=$(mktemp) &&
  curl -fsSL https://raw.githubusercontent.com/SpoolSense/spoolsense-chroma/main/scripts/install-macos.sh -o "$chroma_installer" &&
  /bin/bash "$chroma_installer"
```

**Raspberry Pi or Linux:** follow the [setup guide](docs/start-here.md).

On Windows and Mac, Chroma opens in your browser when the install finishes. Next
time, use the **SpoolSense Chroma** icon on your desktop.

### 2. Add your filaments

Chroma starts with a test model and five example filaments. Swap the examples
for what's in your printer.

> **Fewer slots?** Click an example you do not need, then **Remove filament**.
> Keep only the filaments you actually have loaded, with at least one slot.

1. Click a filament under **Physical palette** and open **Choose from catalogue**.
   If the catalogue is empty, click **Download catalogue** there. You can choose
   a different filament database in **Settings**.
2. Search for your filament, pick it, then click **Use filament**. If it isn't
   listed, use the color wheel or a saved measurement.
3. Drag the filaments into the same order as the slots in your printer.

### 3. Print a color sample

1. Click **Open 3MF** and choose your model, or stay with the test model.
2. Choose your slicer and click **Download color samples**.
3. Open the file in your slicer. Check that each filament matches the right slot,
   then slice and print. In OrcaSlicer, select your printer first and apply the
   published color settings when you open the file.
4. Compare the **sides** of the sample first. Chroma estimates the color of
   the vertical faces; the top can look different.

Is a color off? Open **Advanced**, click **Edit recipe** next to it, change the
percentages and print another sample.

### 4. Print your model

Happy with the colors? Click **Download converted 3MF**, open it in your slicer
and print.

## Good to know

- **The preview is an estimate.** Filament brand, layer height and print settings
  all change the final color, so print the sample first.
- **Expect more filament changes.** Mixing colors can add print time and purge
  waste. Check your slicer's estimate before a big print.
- **Your models stay with you.** They are processed on the computer running
  Chroma and are not kept. Chroma never controls your printer.

## Go further

All of this is optional.

| I want to... | Guide |
| --- | --- |
| Measure filament color and transmission distance with a TD1S | [TD1S setup](docs/scanner.md) |
| Measure printed colors with a Nix Mini 3 | [Nix Mini 3](docs/guide.md#nix-mini-3-usb-measurements) |
| Pick spools from my Spoolman inventory | [Spoolman](docs/inventory.md) |
| Load slots from Klipper or a Bambu AMS | [Printer connections](docs/integration-plan.md) |
| Find the best extra color to buy | [Extra color finder](docs/palette-advisor.md) |
| Learn every feature | [Full guide](docs/guide.md) |

## Something not working?

| Problem | Try this |
| --- | --- |
| The page won't open | Start Chroma from its desktop icon |
| Filament search is empty | Open **Choose from catalogue** and click **Download catalogue** |
| Bambu Studio says "unavailable" | Finish the [Bambu setup step](docs/start-here.md#your-first-conversion), or use OrcaSlicer |
| The installer says port 8000 is in use | See the [Windows](docs/windows.md#install) or [Mac](docs/macos.md#install) guide |

Still stuck? [Open an issue](https://github.com/SpoolSense/spoolsense-chroma/issues)
and include your computer, printer and slicer version.

To update Chroma, see the [Windows](docs/windows.md#update-chroma),
[Mac](docs/macos.md#update-chroma) or [Pi and Linux](docs/native-updates.md)
guide.

## More

[What's new](CHANGELOG.md) · [How color prediction works](docs/color-prediction.md) ·
[What has been tested](docs/release-readiness.md) · [Development](docs/development.md) ·
[SpoolSense](https://spoolsense.org)

## Credits

Chroma is licensed under [GPL-3.0-only](LICENSE). Color prediction is adapted from
[Prusa's FDM mixer](https://github.com/prusa3d/prusa-fdm-mixer). Filament colors come
from the [Open Filament Database](https://openfilamentdatabase.org) and
[filamentcolors.xyz](https://filamentcolors.xyz). TD1S support uses
[biqu-td1s](https://github.com/j-mak/biqu-td1s) by Jozef Mak under the
[MIT license](src/spoolsense_chroma/biqu-td1s-LICENSE.txt), with
[pySerial](https://github.com/pyserial/pyserial) under
[BSD-3-Clause](src/spoolsense_chroma/pyserial-LICENSE.txt). See all
[third-party notices](docs/third-party-notices.md).
