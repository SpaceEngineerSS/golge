# Phase 3: pipeline-final review (2026-11-15)

For the operator's decision: is the pipeline final, so that the gate sample can be frozen? Nothing in this report has been decided; every rule below was fixed before its result existed.

Chain: `scripts/p3_confirm_chain.sh` on branch `p3-confirm` (final commit `47d3282`), done at 2026-11-15T03:41:16Z. Log: `%LOCALAPPDATA%\golge\Cache\runs\p3_confirm.log`. Supervision journal: `docs/reports/supervision-log.md`.

## 1. ADR 0005: cotrending confirmed on held-out stars (verdict: pass)

200 QLP test stars never used before (40 southern CVZ, 40 northern CVZ, 20 in each of six non-CVZ fields), 537 star-sectors on 23 distinct CCD-sectors; cotrending off against on, Phase 2 null families and realizations. Report: `<data>/campaigns/cotrend/confirm/confirm_report.json`.

| Gate | Result |
|---|---|
| (a) retention per CCD-sector (median paired loss <= 0.05 at every duration) | 6 of 22 measured CCD-sectors over the limit (27 %; limit one third); 1 not measurable (19-1-2, 30-min cadence): **pass** |
| (b) QLP single events, SNR 20, all 200 stars | off 1.67 (1.34-2.02), on 0.19 (0.11-0.29) per star-equivalent: **pass** |
| (b) same, 160 stars outside southern CVZ camera 4 CCD 2 | off 1.34 (1.06-1.65), on 0.20 (0.11-0.33): **pass** |
| (c) QLP-QLP duos, SNR 12 | off 0.082 (0.036-0.133), on 0.014: **pass** |
| (c) QLP-QLP duos, SNR 20 | off 0.025 (0.005-0.048), on 0.004: **pass** |

Intervals are 95 % star-bootstrap. Reported, not gated: cross-star flags 176 -> 111 of 200 stars; periodic rate at SDE 23.4 0.0025 -> 0.0004; every field group lower with cotrending (off 0.37-3.53, on 0.10-0.38).

## 2. Adoption on the pilot

The confirmed configuration (SysRem, k = 9, 600 basis stars, per-CCD-sector retention with 60 stars) on every pilot QLP CCD-sector: 40 of 48 cotrended. Not cotrended and flagged: retention not measurable in 4 (4-2-2, 9-2-2, 17-2-4, 18-2-3; 30-min sectors), over the limit in 4 (36-2-1, 66-4-2, 85-2-3, 88-4-2). `[apply] enabled = true` committed by the chain (`4d8e406`).

## 3. P3.0d recalibration of the pilot

| Item | Phase 2 | Phase 3 |
|---|---|---|
| Window k (search-pass retention target) | TESS-SPOC 4, QLP 10, TGLC none reaches it (set to 12) | the same |
| Masked pass, retention at 40 h | 1.000 | 1.000 (all products); 0.96-0.97 at 50 h, 0.87-0.88 at 60 h |
| Veto | | N = 5: 74 of 3094 bins flagged in 23 CCD-sectors (877 events, 74 stars) |
| Cross-star flags | 19 of 31 stars | 6 of 31 |
| QLP single-event FAR, SNR 20 | 3.12 (1.34-5.36) | 0.37 (0.07-0.78) |
| QLP single-event FAR, SNR 12 | 5.02 (2.48-8.14) | 0.88 (0.33-1.54) |
| TGLC single-event FAR, SNR 20 | 0.59 (0-1.75) | 0.10 (0.03-0.17) |
| TESS-SPOC single-event FAR, SNR 12 | 0.001 | 0.001 |

Thresholds at the per-product target of 0.0090 false events per star-equivalent (`<pilot>/thresholds_p3.json`):

| | TESS-SPOC | QLP | TGLC |
|---|---|---|---|
| Single events | SNR 11.1 | **not reached up to SNR 40** | SNR 30.4 |
| Duos | SNR 5.0 | SNR 14.2 | SNR 5.0 |

Periodic: the Phase 3 curves meet the target at SDE 22.0; the threshold in force stayed SDE 23.4, from Phase 2 (`configs/search.toml [periodic] sde_threshold`, commit `06b4eae`), and every campaign ran with 23.4.

### Benchmark (85 Hawthorn et al. 2024 duos, 10 TOIs)

| Level | Event 1 | Event 2 | Duo recovered | Published alias survives | Surviving aliases, median |
|---|---|---|---|---|---|
| SNR 11.2 (Phase 2) | 68/85 | 65/85 | 43/85 | 6/43 | 8 |
| SNR 11.2 (Phase 3) | 68/85 | 65/85 | 43/85 | 14/43 | 13 |
| SNR 20 (Phase 3) | 38/85 | 34/85 | 19/85 | 5/19 | 13 |

TOIs: 25 of 74 transits recovered at SNR 11.2, period or alias matched for 3 of 10 (Phase 2: 2 of 10).

### Alias development check (Hawthorn hosts with an independent period)

Of the 7 hosts with an independent period, 5 have their duo found. The true alias survives in 5 of the 7 found (host, period) pairs, against 1 of 7 before the timing-tolerant pruning. Lost:
- host 25: TOI 5153.01 (CP, 20.911 d, n = 35) is pruned, while the archive's TOI-5153 b (20.330 d, n = 36) survives; the two literature periods disagree.
- host 85: TOI 5542.01 (CP, 75.125 d, n = 5) is pruned; only one alias survives, and it is not the true one.

### t0_err calibration (labelled-synthetic injections; nothing corrected)

1642 of 3560 injections recovered on 89 stars. With the floored errors the search uses (`z_used`): |z| < 1 0.845 [0.827, 0.862] (target 0.683), |z| < 2 0.957 [0.946, 0.967] (0.954), |z| < 3 0.981 [0.973, 0.987] (0.997): conservative in the core, too many outliers beyond 3 sigma. Bins flagged underestimated: QLP 200 s 16-40 h; TGLC 1800 s 8-16 h and 16-40 h; TGLC 600 s 16-40 h, all long durations. The report proposes inflation factors (`<pilot>/t0_calibration_report.json`); applying them is the operator's decision.

## 4. For the decision "is the pipeline final?"

1. **QLP single-event threshold.** Even with cotrending, the QLP rate stays above the per-product target at every SNR up to 40 (0.37 at SNR 20 against 0.0090). Phase 2 set SNR 20 provisionally for the same reason. A QLP threshold is needed before the gate (raise the grid, accept a higher QLP rate with its stated cost, or rely on duo TCEs for QLP).
2. **t0_err tails.** Long-duration bins underestimate the timing error, which feeds the alias pruning; the two lost true aliases above may be cases of it. Decide whether to apply the proposed inflation before the gate.
3. **TGLC window k.** As in Phase 2, no k reaches the search-pass retention target for TGLC; k = 12 stays by decision.
4. **Limb darkening for the gate.** Code ready on `p3-gate`; the Claret (2017) table is not yet fetched or verified, because CDS was unreachable on 2026-11-15. `configs/validation.toml` stays provisional until then (open questions 7 and 8).
5. **Merges.** `p3-confirm` (the chain, its fixes, `[apply]` on) and `p3-gate` (mypy over scripts, background flag, gate code, limb-darkening model) go into main after this review, through the gate.

## 5. Fixes during the run (each through the hook; no pre-registered rule changed)

- Field-rule cones read as small cached tiles after MAST timed out (`4ebc2f7`), then three at a time (`22c806b`).
- Transient MAST, AWS and TIC failures retried for up to 2 h per call, and chain steps rerun after network failures (`0b14704`, `6135100`).
- A configuration key removed by mistake was restored, and the chain now checks every key before it starts (`5f15d3f`, `f52f12b`).
- The chain is launched through WMI, outside the session, after an app update stopped it.
- The re-ingest now runs before adoption (`f7ebcf2`), and a Phase 2 override that claimed new outputs was retired (`47d3282`).
- A test of mine set the main repository to bare through an inherited `GIT_DIR`. The setting was restored by the operator, and the cause is fixed on `p3-gate` (`2616c6b`).
