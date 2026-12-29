# A masked pass that finds no dip is kept as a measurement

**Label: exploratory, validation incomplete.** This report records a defect found on 2026-12-19 while reading the paper's survivor table, with its fix and a test. **Status (2026-12-19): the fix of section 5 is approved by the operator and applied, for future campaigns only (section 8). No campaign is re-run**, and every campaign's output stays as it was written.

## 1. What was seen

Table 2 of the survey paper lists campaign 11's only survivor, TIC 73243990 (single, BTJD 3337.40), with a depth of -0.3 ppt, a duration of 55.5 h and an SNR of 12.6. A transit-like single event with a negative depth should not have been promoted.

## 2. What the files say

The table prints the promoted row as it is: `previews/campaign-11/promoted_tces.csv` and `previews/campaign-11/triage/triage_tces.csv` both give depth -0.00029, depth_err 0.00010, SNR 12.63, `measurement_pass = masked`. The paper does not measure the depth differently. The star's own search output on TIKE (`campaigns/campaign-11/search/observed/tic73243990_detections.parquet` and `_tces.parquet`, run `20261213T054320Z-3994e187`, TESS-SPOC, Sector 74) holds both passes of the event:

| Pass | t0 (BTJD) | Duration (d) | Depth (ppt) | SNR | Coverage |
|---|---|---|---|---|---|
| search (detection) | 3336.244 | 2.313 | +0.50 ± 0.04 | 12.63 | 1.00 |
| masked (measurement) | 3337.400 | 2.313 | -0.29 ± 0.10 | -2.83 | 0.73 |

So the search did **not** promote a brightening. The search pass found a dip of 0.50 ppt at SNR 12.6, above the TESS-SPOC threshold of 11.2 in force for that run. The masked pass, which detrends the sector again with the event kept out of the trend fit, found **no dip**: the best box it could place has a negative depth and SNR -2.8, and lies 1.157 d after the detection. That is the edge of the masked pass's reach for this duration, `min(t0_half_width × d, half_width - d/2)` = 1.156 d. The dip the search pass saw was made by the per-duration detrend, and it disappears when the event is excluded from the trend. The search summary counts this masked pass as a success (`n_masked_failed = 0`).

## 3. Why the code lets it through

- `golge.search.single.refine` keeps the highest-SNR box near the event and returns it whatever its sign. When every box has SNR ≤ 0 it returns the least negative one, at the edge of the reach, instead of reporting that the masked pass found nothing.
- `golge.search.pipeline.masked_detection` treats any box `refine` returns as the masked measurement. It returns `masked = None` (counted in `n_masked_failed`) only when no box has enough coverage.
- `golge.search.pipeline._single_row` promotes on the search-pass SNR (`snr = found.snr`) and reports the masked pass's t0, duration and depth (`STATISTIC_DEFINITIONS["single"]`). Nothing compares the two passes, so a TCE can carry the search pass's SNR next to a masked depth of the opposite sign.

The consequences go beyond the printed depth. Every triage column of such a TCE is measured at the masked t0, here 1.16 d after the detection: edge distance, same-time count, background excursion, cross-product and shape. The stellar-depth rule cannot act on a negative depth (no companion radius). The duo pairing uses masked-pass events, so such an event can also enter a duo with a shifted time and a negative depth.

## 4. How often (every campaign's newest preview table, 2026-12-19)

| | Promoted | Depth ≤ 0 | On review-sized stars | Surviving |
|---|---|---|---|---|
| singles, campaigns 1, 2, 4-20 | 7,657 | 6 | 2 | 1 (TIC 73243990) |
| duos, the same campaigns | 180,622 | 2 (at least) | | |

Per campaign (promoted single events and duos, and those with a depth ≤ 0):

| Campaign | Singles | Depth ≤ 0 | Duos | Mean depth ≤ 0 |
|---|---|---|---|---|
| 1 | 258 | 0 | 2,411 | 0 |
| 2 | 498 | 0 | 6,989 | 0 |
| 4 | 556 | 3: TIC 441631696 at BTJD 2586.98, 2960.71 and 2407.00 | 37,654 | 1: TIC 441631696, 2586.98 and 2960.71 |
| 5 | 157 | 0 | 6,009 | 0 |
| 6 | 518 | 0 | 23,436 | 1: TIC 94367295, 3233.22 and 3642.71 |
| 7 | 760 | 0 | 5,764 | 0 |
| 8 | 374 | 0 | 1,840 | 0 |
| 9 | 46 | 0 | 1,176 | 0 |
| 10 | 549 | 0 | 26,521 | 0 |
| 11 | 726 | 1: TIC 73243990 at 3337.40 (survivor) | 22,605 | 0 |
| 12 | 132 | 0 | 2,086 | 0 |
| 13 | 231 | 0 | 3,346 | 0 |
| 14 | 29 | 0 | 11 | 0 |
| 15 | 308 | 0 | 4,609 | 0 |
| 16 | 218 | 0 | 9,416 | 0 |
| 17 | 807 | 1: TIC 357187557 at 2572.37 | 4,030 | 0 |
| 18 | 450 | 1: TIC 63400953 at 1796.60 | 3,213 | 0 |
| 19 | 132 | 0 | 342 | 0 |
| 20 | 908 | 0 | 19,164 | 0 |

For single events the count is exact: a masked depth ≤ 0 is a masked SNR ≤ 0, which is the defect. For duos it is a lower bound. A duo's depth is the mean of its two masked depths, so a duo can pair an event whose masked pass found no dip with a deeper one and keep a positive mean; the preview tables do not carry each event's depth. A masked pass with a positive but much smaller SNR than the search pass is not the defect and is not counted.

## 5. Proposed fix

In `golge.search.single.refine`, report that the masked pass found no event when its best box does not dim:

```python
    for trial in _masked_boxes(sector_data, event, durations, cfg):
        if best is None or trial["snr"] > best["snr"]:
            best = trial
    if best is not None and not best["snr"] > 0:
        # No box near the event dims: the masked pass found no event.
        return None
```

Its effects, as the code stands:

- The detection keeps its search-pass SNR, so **promotion does not change**. The TCE row falls back to the search pass's t0, duration and depth (`measurement_pass = search`), and `n_masked_failed` counts the event. For TIC 73243990 the row would read BTJD 3336.24, +0.50 ppt, SNR 12.6.
- The event no longer enters the duo pairing (`masked_detection` events with `masked = None` are not paired), so the two duos with a negative mean depth would not form. The null realisations run the same code, so the duo false-alarm rates could move slightly.
- The triage columns would be measured at the detection time.

**What this fix does not decide:** whether a TCE whose masked pass finds no dip should be promoted at all. The masked pass is the measurement used downstream. A promotion condition on it, for example a masked SNR above some floor, would be a rule that judges data. It would need its own pre-registration, the injection recovery to measure what it costs, and the false-alarm rates measured again. It is not proposed here.

## 6. Proposed test

The test was run against the current code (it fails: the masked pass keeps a box with SNR -14.3) and against a scratch copy of the package with the fix (it passes, as do the 19 tests of `tests/unit/test_search.py`). It is not added to the repository until the fix is approved, because it would fail there.

```python
def test_refine_returns_none_when_the_masked_flux_has_no_dip() -> None:
    cfg = load_config("search")["single"]
    masked_cfg = load_config("detrend")["masked"]
    durations = single.duration_grid(cfg, 1.5)
    trial = min(durations, key=lambda d: abs(d - 30 / 24))
    t0 = 13.0
    time = np.arange(0.0, 27.0, 600 / 86400)
    rng = np.random.default_rng(5)
    flux = 1.0 + rng.normal(0.0, 1e-3, time.size)
    # What the search pass saw as a dip is, once the event is kept out of the
    # trend fit, a slight brightening: every box near the event has SNR < 0.
    half = 0.5 * float(masked_cfg["width_factor"]) * trial
    flux[np.abs(time - t0) < half] += 1.5e-3
    event = single.SingleEvent(
        t0_btjd=t0,
        duration_days=trial,
        depth=2e-3,
        depth_err=2e-4,
        snr=12.0,
        coverage=1.0,
        n_points=180,
        sector=30,
        product="TESS-SPOC",
        sigma_w=1e-3,
        sigma_r=0.0,
        window_days=3.4,
    )
    found = single.refine((time, flux, 600 / 86400), event, durations, (cfg, masked_cfg))
    assert found is None
```

A second test would check, in `masked_detection`, that such an event gives `Detection(event, None)` and a single row with `measurement_pass = "search"`. The existing `test_single_row_labels_both_passes` already covers the row's side.

## 7. What the defect can and cannot do

Promotion uses the search pass, which the defect does not touch, so the defect **cannot remove a real dip**: every event above threshold in the search pass was promoted as before. It **can keep a spurious one**: an event that the search pass saw only because of its own detrend is reported with the masked pass's time and depth instead of being reported as unconfirmed, and its triage columns are measured at a time where nothing happens.

## 8. Decision and fix (2026-12-19)

The operator approved the fix of section 5, for future campaigns only, and no re-run. `golge.search.single.refine` now returns None when its best box has SNR ≤ 0, so the masked pass is reported as failed (`n_masked_failed`) and the TCE row falls back to the search pass. The test of section 6 is `test_refine_returns_none_when_the_masked_flux_has_no_dip` in `tests/unit/test_search.py`. The fix lands in the commit that adds this section.

- Campaigns 1 to 20 keep their outputs. Their tables carry the six single events and two duos above.
- `golge.search.remeasure`, which re-measures stored detections to check that they reproduce, will report these events as not reproduced under the new code. That is the fix, not a fault of the stored files.
- The paper says so in Section 5 and marks TIC 73243990's row in Table 2. The research note is about TIC 28245562 and is not affected.
- Not decided: a promotion condition on the masked pass (section 5, last point), which would need its own pre-registration.
