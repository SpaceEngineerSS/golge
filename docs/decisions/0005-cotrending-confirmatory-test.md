# 0005. Ensemble cotrending, confirmatory test on held-out stars

- Status: Accepted 2026-11-15: the confirmatory test passed, and ensemble cotrending for QLP was adopted in commit `4d8e406`. Pre-registered 2026-11-13, before any light curve for the test was downloaded
- Date: 2026-11-13
- Author: Mehmet Gümüş

## Context

ADR 0004 ended in its pre-registered outcome 3 (2026-11-05):
- B measured a minimum basis size in 18 of 29 CCD-sectors (criterion: 0.8 of them).
- In the 11 others, held-out beta still falls from N = 80 to N = 320.
- Pooled retention passed.

The ADR 0004 diagnostic, on the 33 pilot QLP stars, showed a large false-alarm effect:
- single events at SNR 20, 3.12 per star-equivalent with cotrending off (star bootstrap 1.34-5.36);
- 0.17 with it on (0.004-0.43).

That result is diagnostic only: the pilot stars are not held out, and k and the method were chosen on related data.

This ADR tests the effect as a confirmatory study. The test uses QLP stars used nowhere before, and every rule was fixed and committed before any of their light curves were downloaded.

The southern CVZ camera 4 CCD 2 field stays a candidate for P3b TGLC re-extraction (ADR 0003 b) whatever the outcome, because of its crowding. That is planned separately.

## Decision

All values are in `configs/cotrend.toml [confirm]` and `[confirm.gate]`, with their rationale. The null-search settings are those of `configs/search.toml [far]`.

### Hypothesis

SysRem cotrending with k = 9 lowers the QLP false-alarm rate. It uses one basis per CCD-sector, from the available QLP stars of that CCD-sector up to a cap.

### Configuration under test (QLP only)

- **Method:** SysRem with k = 9, the method and k of the B study by the stage 1 rules.
- **Basis stars:**
  - every QLP star confirmed on the CCD-sector by its light-curve header;
  - no magnitude cut, as in stage 1 and B;
  - excluding campaign stars, stage 1 and B stars, and this test's test and retention stars;
  - at most `basis_cap = 600`, drawn at random.
- **Why 600:** B showed no converging basis size. Power-law fits of beta(N) to the B ladder put "within 5 % of the asymptote" beyond 10^4 stars in most CCD-sectors. The cap is therefore a cost choice, 1.25 times B's 480-star reference (operator decision), and the test confirms exactly that cap.
- **Too few stars:** a CCD-sector with fewer than `basis_min = 200` stars gets no basis and is flagged. Its stars are searched uncotrended in both arms.
- **Fitting:** leave-one-out as in `golge.cotrend.apply`.

### CCD-sectors

Chosen by the rule in `golge.cotrend.confirm` and `scripts/p3_confirm_fields.py`, from metadata only: TESScut sector lists at each field centre, and MAST QLP observation counts. No light curve is read.

- **Southern CVZ** (centre RA 90.0°, Dec −66.6°) and **northern CVZ** (RA 270.0°, Dec 66.56°):
  - the CCD-sectors where TESScut puts the centre on camera 4 CCD 2;
  - 3 from the earliest and 3 from the latest observing year in that list.
  - At both centres TESScut lists only Sector 56 and later (queried 2026-11-13), so the CVZ pairs are years apart rather than in different photometry eras.
- **Six non-CVZ fields:**
  - centres drawn uniformly on the sky between ecliptic latitudes 15° and 60° (both hemispheres), with seed 20261113;
  - kept when at least 5° from every stage 1 field centre, every pilot star and every field already accepted;
  - the centre must be observed in a sector before Sector 56 and in one from Sector 56 on, and one CCD-sector is drawn per era;
  - each chosen sector must hold at least 1,000 QLP observations within 2°.
- **Order of preference** within every choice:
  1. CCD-sectors of no pilot star and in neither stage 1 nor B;
  2. then CCD-sectors of no pilot star;
  3. then any.
- **Membership:** a star belongs to a CCD-sector only if its light-curve header confirms it.

The chosen fields and CCD-sectors are listed below. They are committed before any download.

### Test stars

- **How many:** 40 in the southern CVZ, 40 in the northern CVZ, and 20 per non-CVZ field. That is 200 in all, about 160 of them outside southern CVZ camera 4 CCD 2.
- **Magnitudes:** half in Tmag 10-12 and half in Tmag 12-13.5 (header TESSMAG), the campaign's QLP bins.
- **Coverage:** each needs QLP light curves on its field's listed CCD-sectors in at least two different years.
- **Exclusions:** every pilot, benchmark, stage 1 and B star.
- **Draw:** seeded, from the field cone (2°). If fewer stars are eligible, all are taken and the shortfall is reported.
- **Sectors searched:** a test star's QLP sectors on the listed CCD-sectors, identical in both arms.

### Retention stars

- 60 per CCD-sector, in no basis and not test stars.
- Labelled-synthetic transits (`synthetic=True`) of 2, 6, 12, 24 and 40 h at depth 0.005 (`[study]`).
- The transits are injected before the basis is built, as in `golge.cotrend.study.retention`.

### Design

The same test stars and sectors are searched with cotrending off and on.

- **Null search, as in Phase 2:** families shuffle and inverted, 125 realizations, 12 periodic realizations, a 1000-resample star bootstrap, seed 20261103.
- **Pipeline:** the P3.0d pipeline on both arms, with the orbit-boundary fix merged and the background mask off.
- **Rates:** per star-equivalent. An arm's adopted rate is the larger of its two families, as in Phase 2.

### Acceptance (all pre-registered)

**(a) Retention, per CCD-sector.**
- At each duration the CCD-sector's median paired loss is taken over its 60 stars. The paired loss of one star is its retained depth with detrending only, minus its retained depth when cotrended without masking the transit.
- That median must be at most 0.05 at every duration.
- A CCD-sector above the limit is not cotrended and is flagged. Its stars stay uncotrended in the on arm too, so the on arm is the pipeline as it would be adopted.
- If more than a third of the CCD-sectors fail, the test fails.
- **Retention not measurable** (operator decision, 2026-11-13, before the field list was committed). A CCD-sector where the retention study records no injection is "retention not measurable": no retention star has enough usable cadences (the study needs 1,000; B recorded none in its 30-min Sectors 9 and 17).
  - It is not cotrended and is flagged, and its stars are searched uncotrended in both arms.
  - It is not a retention failure: it is left out of both the numerator and the denominator of the one-third limit.
  - If more than half of all the test's CCD-sectors are not measurable, the test stops after the retention step, before any null search, and is reported as "inconclusive on retention".
- The pooled loss is reported, not gated.

**(b) Single events at SNR 20.**
- The on-arm upper 95 % star-bootstrap bound must lie below the off-arm lower bound.
- This must hold in two strata: all test stars, and the test stars outside southern CVZ camera 4 CCD 2.
- **Degenerate stratum:** a stratum is degenerate when its off-arm lower bound is zero, or its off-arm rate is at or below the 0.01 per star target (`[far] target_per_star`).
  - A degenerate stratum is recorded as "inconclusive: no false-alarm rate to remove" and reported. It cannot fail (b).
  - If one stratum is inconclusive, the verdict is decided by the other gates.
  - If both strata are inconclusive, the verdict is "inconclusive". Cotrending is not adopted, and the outcome goes to the operator for a decision.

**(c) QLP–QLP duos at SNR 12 and at SNR 20.** At each SNR, the on-arm rate must be at most the off-arm upper 95 % bootstrap bound. Zero in both arms passes.

**Reported, not gated:**
- single events at SNR 12 and 40, duos at SNR 40, and the Poisson intervals;
- each field group;
- the cross-star flags;
- the periodic (SDE) rate.

**Outcome:**
- **Pass:** cotrending is adopted with this configuration. Flagged CCD-sectors stay uncotrended, and P3.0d runs with it.
- **Fail:** the fallback is P3b TGLC re-extraction (ADR 0003 b). No rule is loosened after the fact.
- **Inconclusive** (both strata of (b), or retention not measurable in more than half of the CCD-sectors): reported for the operator's decision; nothing is adopted.

### Sample-size argument

The argument is a simulation built on the diagnostic's per-star QLP single-event counts at SNR 20 (33 stars, 125 realizations, both families):
- for each N, stars are drawn N at a time with replacement;
- each arm gets the star bootstrap of `golge.search.far.rate_curve`;
- the power is the fraction of draws in which the on-arm upper bound lies below the off-arm lower bound.

| Scenario | N = 30 | 60 | 100 | 150 | 200 |
|---|---|---|---|---|---|
| Diagnostic effect (about 18×) | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| Diagnostic without its five southern CVZ stars (off 1.37, on 0.065) | 0.98 | 1.0 | 1.0 | 1.0 | 1.0 |
| On arm = 0.25 × off, per-star binomial thinning | 0.34 | 0.97 | 1.0 | 1.0 | 1.0 |
| On arm = 0.5 × off, per-star binomial thinning | 0 | 0 | 0.10 | 0.79 | 1.0 |

Per-star rates are heavy-tailed. In the off arm, 7 of the 33 stars have no event, and the top five have 17-29 per star-equivalent. The sample is therefore sized for a modest effect rather than the diagnostic one:
- 200 stars resolve a halving with power of about 1;
- the roughly 160 stars outside southern CVZ camera 4 CCD 2 resolve a reduction to a quarter or more.

Caveat: the per-star distribution is the pilot's. Non-CVZ stars with fewer sectors give more stars without events.

### Plan changes recorded before the pre-registration commit

- The CVZ groups are split by year rather than by Sector 56, because TESScut lists no earlier sector at either pole centre.
- Basis stars carry no magnitude cut. The plan said "Tmag 9-13.5, as stage 1", but stage 1 and B applied no cut, and the basis follows what was tested.

## Consequences

- One confirmatory answer, on held-out stars, decides whether cotrending enters the pipeline, and no further tuning is possible: the rules, the fields and the gate are fixed in this commit and the next one, which only adds the field list, both before any download.
- Downloads: about 21,000 QLP files (about 12 GB) in the data directory, outside the repository.
- Compute runs as a detached chain, with night mode only for the compute steps. Six workers are used only if the measured peak memory per worker allows it; the default is four.
- If the test fails, the P3b TGLC re-extraction plan follows. Its planning for southern CVZ camera 4 CCD 2 goes ahead in any case.

## Fields and CCD-sectors

Chosen by the field rule from metadata, queried 2026-11-14T03:57:35+00:00 (`fields.json`, sha256 `e71e969a47b8ba6174640069c5f0652d23d794475c2131bb60ba7b333ea042ff`). Written here before any light curve for the test was downloaded.

| Field | Centre (RA, Dec) | CCD-sectors (sector-camera-CCD) | QLP stars in the cone |
|---|---|---|---|
| south_cvz | 90.0000, -66.6000 | 62-4-2 (pilot) (stage 1/B); 66-4-2 (pilot) (stage 1/B); 68-4-2 (pilot) (stage 1/B); 90-4-2 (pilot) (stage 1/B); 93-4-2 (pilot) (stage 1/B); 95-4-2 (pilot) (stage 1/B) | 62-4-2: 1021, 66-4-2: 1138, 68-4-2: 1186, 90-4-2: 1094, 93-4-2: 1120, 95-4-2: 1164 |
| north_cvz | 270.0000, 66.5600 | 56-4-2 (pilot) (stage 1/B); 58-4-2 (pilot) (stage 1/B); 60-4-2 (pilot) (stage 1/B); 82-4-2 (pilot); 84-4-2 (pilot); 86-4-2 (pilot) | 56-4-2: 1003, 58-4-2: 1008, 60-4-2: 1146, 82-4-2: 1050, 84-4-2: 1020, 86-4-2: 1046 |
| field1 | 71.5283, 44.2864 | 19-1-2; 73-1-2 |  |
| field2 | 162.3986, -32.2144 | 36-2-4; 90-2-4 |  |
| field3 | 295.1123, -43.0094 | 27-1-1; 94-1-1 |  |
| field4 | 278.8883, -70.9513 | 13-2-1; 93-2-2 |  |
| field5 | 116.1755, 42.4664 | 47-1-2; 60-1-1 |  |
| field6 | 60.2186, 42.6459 | 19-1-2; 59-1-2 |  |

CCD-sectors: 24. Non-CVZ draws: 6, rejected: none.
