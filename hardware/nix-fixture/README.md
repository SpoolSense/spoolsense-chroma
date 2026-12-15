# Nix Mini 3 measuring fixture

A printed fixture that holds a Nix Mini 3 colour sensor over a printed
swatch (the "coupon"), the same way every time. Same position, same
pressure, no side light: so two scans of the same swatch give the same
numbers.

Status: printed and test-fitted on a real Nix Mini 3. All parts fit.

| Coupon in the tray | Nix in the sleeve | Diagnostic tile in the slot |
|---|---|---|
| ![Yellow coupon in the black tray](images/tray-coupon.jpg) | ![Nix Mini 3 in the sleeve, USB-C plugged in](images/nix-in-sleeve.jpg) | ![Nix diagnostics tile in the tray slot](images/tray-white-tile.jpg) |

## Parts

Print files are in `print/`. Each `.3mf` and `.stl` is already laid in its
print orientation. `step/` has the same parts as `.step` files for editing
in other CAD tools.

| Part | File | Print | What it does |
|------|------|-------|--------------|
| Tray | `tray.3mf` | 1, matte black | Base. Holds the backing and coupon in a pocket, the sleeve in an octagon lip, and the Nix diagnostics tile in a side slot. |
| Sleeve | `sleeve.3mf` | 1, matte black | Holds the Nix centred over the coupon and blocks side light. Keyed, so it goes in one way. Has a slot for the USB-C plug. |
| Backing | `backing.3mf` | 2: one black, one white | Plate under the coupon. See "Why a backing". |
| Coupon | `coupon_bambu.3mf` | 1 per colour | The swatch you measure. 40 x 24 x 4 mm, with a sample ID on its top edge. |
| Fit-check rings | `fitcheck_all.3mf` | optional | Three thin rings (39.5, 39.7, 39.9 mm across the flats) to test the Nix fit before printing the sleeve. |

`fixture_all.3mf` has the tray, backing, coupon and sleeve on one plate.
`coupon.3mf` / `.stl` is the coupon with the ID "C001" already cut in. Use
`coupon_bambu.3mf` if you want to change the ID.

## Print settings

No part needs supports.

| | Tray, sleeve | Backing | Coupon |
|-|--------------|---------|--------|
| Layer height | 0.2 mm | 0.2 mm | 0.2 mm |
| Walls | 3 | 3 | 3 |
| Infill | 15% grid or gyroid | 100% | 100% rectilinear |
| Other | | monotonic top surface | seam at back, 5 mm brim, no ironing, no fuzzy skin |

> [!CAUTION]
> **Print the coupon standing up. Do not lay it flat.**
>
> The file loads standing on its long thin edge. Keep it that way. The face
> the Nix measures must be a printed side wall, because walls are what you
> see on the outside of a real print.
>
> A face printed flat (a top or bottom surface) looks different: different
> texture, sheen and line pattern. With colour mixing it is worse. A wall
> shows every layer side by side, the way the mix looks on a real part. A
> flat top shows only the last few layers. A coupon printed flat gives the
> wrong colour.

> [!WARNING]
> **The coupon can come off the plate.**
>
> The coupon stands 24 mm tall on a 4 mm edge. A tall, thin part like this
> comes loose easily, in one colour or in a colour mix. At high speed the
> nozzle can knock it off the plate.
>
> To prevent this:
> - Print it slower (for example, a slower speed mode in your slicer).
> - Use glue stick, or the adhesive that is right for your filament and
>   plate.
> - Keep the 5 mm brim.

### Change the coupon ID in Bambu Studio

1. Open `print/coupon_bambu.3mf`.
2. In the object list, open the coupon and click the `text_shape` part.
3. Type the new ID.

The ID is cut into the top edge when Bambu slices. Tested in Bambu Studio.

## Assemble and measure

1. Put a backing in the tray pocket.
2. Put the coupon on the backing, measuring face up. The cut corner goes
   to the cut corner of the pocket.
3. Drop the sleeve into the tray lip, key into the key slot.
4. Put the Nix into the sleeve, measuring window down.
5. Scan.

To check repeatability, lift the Nix out, put it back, and scan again.
The readings should be nearly the same.

The finger notches on each side of the pocket let you lift the coupon out.

### White tile

The Nix diagnostics tile (54 x 29 x 1.15 mm) slides into the slot on the
tray side: white patch end first, white side up, QR end out. It stops
with the white patch under the Nix window. Take the coupon out first.

## Why a backing

For most swatches the backing does not change the reading. It matters for
filaments that let light through (translucent, silk, light colours):

- Some of the Nix's light goes through the swatch, hits what is under
  it, and comes back. A fixed backing keeps "what is under it" the same.
- Scan one swatch on the black backing, then on the white one. If the
  readings match, the swatch is opaque and the reading is its true colour.
  If they differ, the filament is translucent at 4 mm.

Always note which backing you used.

> [!NOTE]
> **Not fully tested yet.** The fit is tested. The black/white backing
> comparison is not tested on real coupons yet.
>
> Future use: TD (transmission distance, how much light a filament lets
> through). Thin coupons scanned on the black and on the white backing
> could give a TD value from the Nix. The plan is to check those values
> against a TD-1.

## Fit notes

- The Nix Mini 3 measures 39.28 mm across the flats. The sleeve hole is
  39.5 mm (0.11 mm clearance each side), from the fit-check ring that
  fit best.
- The USB-C port is on the flat a quarter turn from the lanyard hole. The
  sleeve's USB slot is on the side away from the tile slot.
- If your printer prints holes tight or loose, print the fit-check rings
  first. Test with a ring held flat and slid down over the Nix's middle
  band. The Nix's bottom edges are bevelled, so a ring lying on the table
  round the bottom always feels loose.
