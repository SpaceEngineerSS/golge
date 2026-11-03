# Phase 2: detrending window benchmark

Date: 2026-11-03. Campaign: pilot (`configs/selection.toml`). All injected transits are labelled synthetic (`synthetic = True` in every row file).

## Method

- **Injection.** Box-like transits (batman, Kreidberg 2015) of depth 0.5% are injected into real pilot light curves.
  - Per product: 30 segments, 3 injections per segment and duration.
  - Seed 20261103 (`configs/detrend.toml [benchmark]`).
- **Measurement.** Each segment is detrended twice with the same mask and window, with and without the injection. Retained depth is the mean in-transit difference divided by the injected mean deficit, so the star's own noise and variability cancel.
- **What it cannot measure.** Attenuation by a product's own systematics correction, such as SPOC PDC, which happened before publication.
- **Window benchmark** (`golge detrend --benchmark`): window = k × d with no floor or cap, over k in {2, 3, 4, 5, 6, 8, 10, 12} and durations of 2-30 h.
  - The chosen k is the smallest whose median retained depth is at least 0.9 at every duration up to 30 h.
  - The grid was first {2, 3, 4, 5}. QLP and TGLC reached no k there, so it was extended (commit `21468e6`).
  - `window_benchmark.parquet` sha256 `955a7d939e1098781927677f3afbe55a0628e157570fd7cc4277cd7c6d536342`.
- **Pass benchmark** (`golge detrend --benchmark --passes`): configured k per product, floor 0.5 d, cap 3.4 d, durations 2-60 h.
  - Measured for the search pass, and for the masked pass with the transit excluded from the trend fit over 2 × duration.
  - The mask is misplaced the way the search grid would place it: centre off by up to 0.125 d × duration, duration short by up to a factor 1.25.
  - `pass_benchmark.parquet` sha256 `8295a546023d6cbccaf3d4b19875926a43fe2f80e9db5667b51f52286f46bac3`.
  - Both benchmarks predate the QLP stray-light bit and the outlier cut. Those change which cadences are masked, not the detrending.

## Window benchmark: median retained depth (k, no floor or cap)

| Product | k | 2 h | 6 h | 12 h | 20 h | 30 h |
|---|---|---|---|---|---|---|
| TESS-SPOC | 3 | 0.898 | 0.880 | 0.889 | 0.863 | 0.858 |
| TESS-SPOC | 4 | 0.973 | 0.974 | 0.972 | 0.965 | 0.968 |
| QLP | 4 | 0.792 | 0.774 | 0.763 | 0.763 | 0.761 |
| QLP | 8 | 0.903 | 0.889 | 0.882 | 0.885 | 0.875 |
| QLP | 10 | 0.921 | 0.913 | 0.905 | 0.902 | 0.901 |
| TGLC | 10 | 0.910 | 0.907 | 0.896 | 0.888 | 0.876 |
| TGLC | 12 | 0.928 | 0.921 | 0.910 | 0.897 | 0.885 |

- **Chosen k:** TESS-SPOC 4, QLP 10. TGLC misses the target: 0.885 at k = 12, the largest value tested. It is set to 12 (`configs/detrend.toml [window] k`).
- **Retention follows depth over per-point scatter.** At k = 3 it rises from about 0.66 when depth/sigma < 0.5 to about 0.88 when depth/sigma > 4.
  - At low depth/sigma the biweight behaves like a running mean and keeps about 1 - 1/k of the depth.
  - The product comparison is therefore confounded by cadence and brightness. QLP segments are mostly 200 s, with median depth/sigma 1.3; TESS-SPOC segments are 600 s, with 5.0.
- **TESS-SPOC does not retain less than QLP.** At matched depth/sigma > 4, TESS-SPOC keeps 0.895 and QLP 0.844. No change to the product priority is proposed.

## Pass benchmark: median retained depth (configured k, floor 0.5 d, cap 3.4 d)

| Product | Pass | 2 h | 6 h | 12 h | 20 h | 30 h | 40 h | 50 h | 60 h |
|---|---|---|---|---|---|---|---|---|---|
| TESS-SPOC | search | 0.988 | 0.974 | 0.969 | 0.955 | 0.754 | 0.532 | 0.379 | 0.254 |
| TESS-SPOC | masked | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.961 | 0.865 |
| QLP | search | 0.907 | 0.908 | 0.856 | 0.756 | 0.625 | 0.497 | 0.382 | 0.302 |
| QLP | masked | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.971 | 0.868 |
| TGLC | search | 0.941 | 0.930 | 0.851 | 0.745 | 0.630 | 0.509 | 0.378 | 0.294 |
| TGLC | masked | 1.000 | 1.000 | 1.000 | 0.999 | 1.000 | 1.000 | 0.965 | 0.885 |

- **The cap binds above cap / k.** The search pass loses depth beyond about 20 h, and long transits reach detection with reduced SNR. Completeness at long durations is measured in Phase 3.
- **The masked pass keeps the full depth up to 40 h.** The masked span, at least 1.6 × duration even with the grid errors, still covers the transit.
- **Above about 41 h the masked pass falls short.** There the mask (2 × d) is wider than the 3.4 d window, so the trend at the transit centre is undefined. Pilot T14_max reaches 56.7 h.
- **The masked 1.000 values hold only when the mask covers the transit.** They do not include refit errors.
