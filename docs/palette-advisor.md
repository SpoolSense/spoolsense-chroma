# Extra-filament advisor

Load a model and choose the current physical palette, then select **Find an extra
color**. The advisor reads the selected database's local cache. Download a
catalogue first if it is unavailable. It does not refresh the database or change
the palette automatically.

The report compares area-weighted mean and worst target ΔE2000 before and after
adding each shortlisted candidate. Smaller values are better. Candidates need
the same canonical material as the palette; confirm actual printing compatibility
and a free physical slot before adding one. Chroma allows up to 16 slots.
An explicit addition clears recipe overrides and any active print calibration,
as other palette changes do.

## How recommendations are ranked

Both baseline and candidate comparisons use the general Yule–Nielsen prediction.
Measured base-filament Lab is used when available; catalogue HEX remains an
estimate. Printed calibration and the fewer-filaments preference are excluded
from both sides so the comparison uses the same assumptions. Manual recipe
overrides remain fixed during comparison.

The first pass ranks catalogue candidates by their potential to improve the
model's colors. A bounded shortlist is then evaluated with plain and mixed
recipes involving the new slot. The report exposes the number scanned and
evaluated. This is a search heuristic, not an exhaustive optimum across the
whole catalogue. Similar optical entries are deduplicated. Public mode excludes
private manual catalogue entries and overrides.

Surface-area weighting emphasizes colors covering more of the model. When
areas are unavailable, targets receive equal weight. A recommendation may
improve the weighted mean while leaving the worst target unchanged or worse;
both figures are shown. No predicted gain means no recommendation.

These predictions do not prove printed accuracy, account for transmission
distance, or estimate purge and tool changes. Test promising recipes with
numbered swatches before committing to a larger print.
