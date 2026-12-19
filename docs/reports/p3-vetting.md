# Vetting the transit-like survivors of campaigns 17 to 20

**Label: exploratory, validation incomplete.** No detection here is called a planet. A survivor that passes every test below may be called a **candidate** (the third detection stage); none is a vetted candidate, which needs the validation gate (`configs/validation.toml`). Nothing here changes the search, its triage or a threshold.

## Part A. Pre-registration (2026-12-19, written before any result was computed)

### A1. The targets

Three of the 19 triage survivors of campaigns 17 to 20 (code `3c9ee73`) look transit-like on the operator's reading of the survivor figures (`previews/campaign-<N>/triage/survivors`). The values are the operator's, from the triage tables on TIKE; none was computed here.

| # | TIC | Campaign | Kind | Events (BTJD, sector) | Depth | T14 | Both products | Star | TIC contamination | ExoFOP (2026-12-19) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 171516986 | 20 | duo | 2587.53 (s47), 3268.33 (s72) | 8.4, 9.0 ppt | 3.8 h | yes | Teff 6524 K, R 1.60 R☉ | 0.002 | no TOI, no CTOI |
| 2 | 28245562 | 18 | single | 3630.68 (s85) | 8.1 ppt | 3.8 h | yes | | 0.045 | no TOI, no CTOI |
| 3 | 176968859 | 19 | single | 2675.62 (s50) | 10.2 ppt (TESS-SPOC), about 25 ppt (QLP) | | yes | | 0.13 | no TOI, no CTOI |

What was known when this was written: the table above, and that the operator read the figures as transit-like. No cutout, Gaia, SIMBAD or VSX query was made for these stars, no light curve of them was read here and no fit was run before this part was committed. The levels are in `configs/exploratory.toml [vetting]`, committed with this text.

### A2. The tests

Each test gives **PASS**, **FAIL** or **INCONCLUSIVE** by the rule written here. "Event" means one transit-like event; the duo has two.

**T1. Pixels.** TESScut cutouts of 15 x 15 pixels around the target in each event's sector. In-event cadences: within 0.4 T14 of the mid-time. Out-of-event cadences: between 1 and 3 T14 from it, on both sides. Cadences with a nonzero quality flag are dropped.

- Difference image: mean out-of-event minus mean in-event flux, per pixel, with its error from the scatter of each pixel's cadences.
- Flux-weighted centroid of the difference image (positive pixels within 3 pixels of its peak) against the target's position. Its error comes from 200 bootstrap draws of the in-event and out-of-event cadences.
- Positions of every TIC and Gaia DR3 star within 2 arcmin, drawn on the images through the cutout's WCS.
- One light curve per pixel of the central 7 x 7, around each event (a figure).
- **Rule:** INCONCLUSIVE when the summed in-minus-out flux over the 3 x 3 pixels around the peak is below 3 times its error (`diff_min_snr`). Otherwise **FAIL** when the centroid lies more than 3 sigma *and* more than 21 arcsec (one pixel) from the target, *and* within 21 arcsec of a neighbour that could cause the event (T2). That is "the dimming is centred on another star". An offset beyond both limits with no such neighbour is INCONCLUSIVE. Otherwise PASS.
- **Rules out:** a blend with a resolved neighbour more than about one pixel away. **Does not rule out:** a source within a pixel of the target, or the target's own companion.

**T2. Neighbours.** Gaia DR3 sources within 2 arcmin, with G, the separation, and the eclipse depth each would need to cause the event if all of its flux fell in the aperture: depth × (1 + 10^(0.4 (G_neighbour − G_target))). That is the least it could need; a real aperture holds only part of a neighbour's flux, so it would need more. A neighbour is ruled out only when this exceeds **100 %**. The target's own Gaia DR3 RUWE (flagged above 1.4; the value is UNVERIFIED, from the Gaia DR2 technical note GAIA-C3-TN-LU-LL-124-01, not checked), `non_single_star` and `phot_variable_flag` are reported.

- **Rule:** PASS when every neighbour is ruled out; otherwise **INCONCLUSIVE**, listing those not ruled out (T1 decides between them where it can). A RUWE flag or a `non_single_star` value above 0 is reported beside the result and does not change it.
- **Rules out:** a blend with any catalogued star too faint to produce the dip. **Does not rule out:** a source fainter than Gaia's limit or unresolved by it.

**T3. Shape.** Each event fitted on its own with a batman model (quadratic limb darkening, Gaussian priors from Claret 2017 as in the gate) and dynesty (400 live points, stopping at Δln Z 0.1), on the searched product's normalised flux within 4 T14 of the mid-time, with a quadratic baseline fitted at every likelihood call. Free: mid-time, radius ratio k (0 to 0.5), impact parameter b (0 to 1 + k), period P (log-uniform from 1 to 3,000 d, circular orbit) and stellar density (Gaussian prior from the TIC `rho` and `e_rho`; when the TIC has none, from `mass` and `rad`; when neither, log-uniform from 0.01 to 100 solar). Reported: k, b, T14, T12 (ingress), T12/T14, the period the fit implies, and the radius k × R★ (TIC `rad` and `e_rad`) in Jupiter radii, all with 68 % intervals.

- Grazing preferred when P(b > 1 − k) > 0.5. V-shaped when the median of T12/T14 exceeds 0.4 (0.5 is a pure V).
- **Rule:** **FAIL** when the 2.5th percentile of the radius exceeds **2 Jupiter radii** (the triage's level). INCONCLUSIVE when grazing or V-shaped is preferred: a grazing geometry makes the radius a lower limit and is the usual shape of an eclipsing binary. Otherwise PASS.
- **Rules out:** a companion too large to be a planet. **Does not rule out:** a diluted eclipsing binary, which shows a shallower, planet-like dip.

**T4 (target 1 only). Two events, one object.**

- **Agreement:** depth and T14 of the two separate fits. **FAIL** when either differs by more than 3 combined errors: the two events are then unlikely to belong to one transiting object (for example a primary and a secondary eclipse).
- **Periods:** P = 680.80 / n for n = 1, 2, ... while P ≥ 1 d. For each P, every predicted mid-time in every sector with data of either product: the event is *observed* when at least half of its T14 window holds good cadences at that sector's cadence. The period is **excluded** when an observed window is shallower than the measured depth by more than 3 times its error. Listed: every period not excluded, with the T14 it implies for b = 0 and the TIC density (circular orbit), and the ratio of the measured T14 to it. A ratio above 1 means the period is long enough only for an eccentric orbit or a lower density; this is reported, not used to exclude.
- **Secondary eclipse:** for each period not excluded, the windows at phase 0.5 (circular orbit) with the same coverage rule; their weighted mean depth with its error. A secondary is **detected** above 3 sigma.
- **Rule:** FAIL on disagreement, or when a secondary is detected at every period not excluded. INCONCLUSIVE when a secondary is detected at some of them (the report names them). PASS otherwise.
- **Rules out:** two unrelated events, an eclipsing binary at the periods where the secondary should have been seen, and the periods the data exclude. **Does not rule out:** an eccentric binary whose secondary falls elsewhere.

**T5 (target 3 only). Two apertures.** On the cutout of the event's sector: the depth through the TESS-SPOC aperture mask (from the light-curve file, placed by its CCD origin) and through circular apertures of radius 1.0 to 4.0 pixels around the target, in steps of 0.5. Also a per-pixel depth map. The QLP file's aperture keywords (`BESTAP`, `SMALLAP`, `LARGEAP`) are reported as read; the test does not depend on how they are read.

- **Rule:** PASS ("the difference follows from the apertures") when the depth through the SPOC mask agrees with the TESS-SPOC depth within 2 sigma, *and* some circular radius gives a depth within 2 sigma of the QLP depth, *and* the per-pixel map peaks within one pixel of the target. FAIL when the first two hold and the map peaks on another star: the dimming then comes from that star, and QLP's aperture catches more of it. INCONCLUSIVE otherwise.
- **Rules out:** an unexplained product disagreement. **Does not rule out:** a source within a pixel.

**T6. Catalogues** within 42 arcsec: TESS EB (Prša et al. 2022, `tess_ebs`), VSX (B/vsx/vsx from the VizieR CfA mirror), Gaia DR3 variability (`gaiadr3.vari_summary` of every Gaia source in the radius, and `phot_variable_flag`), SIMBAD (TAP mirrors at CfA, then IDIA), ExoFOP TOI and CTOI (local tables with their retrieval dates).

- **Rule:** **FAIL** when the target matches an eclipsing binary (`tess_ebs`; a VSX eclipsing type as in `[eb_candidates] vsx_eclipsing_types`; a SIMBAD object type of an eclipsing binary, "EB*" or its descendants; a Gaia `vari_eclipsing_binary` classification of the target's own source). INCONCLUSIVE when a neighbour within 42 arcsec matches one of these, or when the target is listed as another variable. PASS otherwise. A service that does not answer is reported by name and the test is INCONCLUSIVE for it.
- **Rules out:** known binaries and variables. **Does not rule out:** what the catalogues have not seen.

### A3. The verdict

- **Candidate:** T1, T3, T6 (and T4 or T5 where they apply) PASS, and T2 PASS or INCONCLUSIVE with T1 PASS.
- **Not a candidate,** with the test named: any FAIL.
- **TCE, vetting inconclusive:** otherwise. The report names what would decide it.

### A4. Outputs

`scripts/p3_vetting.sh <TIC> [<TIC>...]` writes `<data>/previews/vetting@<commit>/<TIC>/`: `vetting.json` (every number and verdict, with the provenance of each catalogue and product, written last), `vetting.md` (one page), `table.csv` (one row per test and event), and figures (difference images, per-pixel light curves, the fit of each event, the period list with its coverage, the aperture curve). The events are read from the newest triage table that lists the star (`<data>/previews/campaign-*/triage/triage_tces.csv` and its re-triages). Light curves are downloaded from MAST if no campaign holds them. Only free, public services are used.

### A5. What this cannot show

- No test here separates a planet from a companion inside one TESS pixel. A dossier would also need high-resolution imaging and radial velocities, which this project does not do.
- The fits assume a circular orbit; an eccentric orbit changes the implied period and density and moves the secondary eclipse.
- FFI cadences blur the ingress and egress: T12 is measured less well at the 10-minute cadence of Sectors 47 and 50 than at the 200 s of Sectors 72 and 85.
- Campaigns 17 to 20 lie in the ecliptic band. A moving object crossing the aperture makes a transit-like dip. T1 shows a moving source as a difference image that is not centred and a centroid that drifts; this is read from the figures, not tested.

---

## Part B. How the code carries out Part A (2026-12-19)

Part A leaves some choices to the code. They were fixed when `scripts/p3_vetting.py` and `src/golge/vetting/` were written, before any of the three stars was vetted, and they change no rule of Part A.

- **Background (T1, T5).** The TESScut flux has, per cadence, the median of the faintest third of the cutout's pixels removed (by time-median flux). Where the flux is already background-subtracted, that median is near zero and nothing changes.
- **Depth of a light curve (T4, T5).** Median good flux between 1 and 3 T14 from the mid-time, minus the mean good flux within T14/2 of it. The same measure is used at the events, in every predicted window and at phase 0.5.
- **Depth in the agreement test (T4).** The fitted k² of each event, with half its 68 % interval as the error; T14 likewise.
- **Depth through the SPOC mask (T5).** The mask is the optimal-aperture bit (value 2) of the file's `APERTURE` extension, placed on the cutout by the CCD origins (`CRVAL1P`, `CRVAL2P` of the file; `1CRV4P`, `2CRV4P` of the cutout). TESS-SPOC removes other stars' flux from its aperture (`CROWDSAP`, the target's share), so the mask's depth is divided by `CROWDSAP` before it is compared. Both values are written.
- **Which catalogue entry is the target's (T6).** An entry that names the target's TIC (ExoFOP, NEA, `tess_ebs`) or its Gaia DR3 source (Gaia variability) is the target's. A VSX or SIMBAD entry is the target's when the target is the TIC star nearest to the entry's position. Every other entry within 42 arcsec is a neighbour's.
- **SIMBAD types (T6).** An eclipsing binary is any type whose `otypedef` path ends in `EB*` (so `EB?`, a candidate, counts). A variable is a type in `[vetting] simbad_variable_types`, read from the CfA mirror's `otypedef` table on 2026-12-19.
- **VSX types (T6).** A type with any part (split at `+` and `|`, with `:` dropped) in `[eb_candidates] vsx_eclipsing_types` is eclipsing; any other VSX entry is a variable.
- **Gaia variability (T6).** A `vari_summary` row with `in_vari_eclipsing_binary` true is an eclipsing binary; any other row is a variable.
- **Which stars get T5.** `[vetting] aperture_test_tics`, target 3 of A1. T4 runs on every duo.
- **The TCE.** The surviving TCE of the star with the highest SNR, from the newest triage table that lists it. If none survives, the TCE of highest SNR, marked as not surviving.
- **Limb darkening.** When the TIC has no Teff or log g, the fit uses u1 = 0.4 and u2 = 0.2 with a prior width of 1.0, and says so in `vetting.json`.
- **Cutouts** are kept under `<data>/cache/tesscut/` and reused.
- **The target's Gaia DR3 source.** The TIC's `GAIA` column holds a Gaia DR2 identifier. Its DR3 counterpart is the nearest in `gaiadr3.dr2_neighbourhood`, as in the gate (`golge.catalog.gaia.match_dr2_to_dr3`), or the DR3 source nearest the TIC position when there is none. The first code read the DR2 identifier as a DR3 one; a trial run on public data stopped on it before any test ran, and this was corrected.

## Part C. Campaigns 17 to 20: the operator's reading of the 19 survivors (2026-12-19)

The triage of campaigns 17 to 20 (code `3c9ee73`, on TIKE) left 19 survivors. The operator read every survivor figure (`previews/campaign-<N>/triage/survivors` on TIKE). The readings are the operator's. None was computed here, and no figure of these campaigns was read on this computer.

| Reading | Survivors |
|---|---|
| Transit-like: vetted under Part A | 3 stars, 5 TCEs: TIC 171516986 (campaign 20, the duo and its two single events), TIC 28245562 (campaign 18), TIC 176968859 (campaign 19) |
| Background excursion or scattered light at the event, stellar variability, or the event not seen in the second product | 14 TCEs on 14 stars |
| **All survivors** | **19 TCEs on 17 stars** |

*Correction of 2026-12-19:* this table first gave the second row as 16, three stars subtracted from 19 TCEs; it is 14 TCEs.

**The operator's readings, star by star (given 2026-12-19, after the paper's first draft).** The source of the paper's survivor table (`paper/readings.csv`) for these 14 TCEs:

| Campaign | TIC | BTJD | Reading |
|---|---|---|---|
| 17 | 26926002 | 3281.63 | not confirmed by the second product (4.1 sigma) |
| 17 | 337697076 | 2540.32 | background excursion |
| 17 | 357332612 | 2572.56 | background excursion |
| 17 | 358713596 | 2558.16 | background excursion |
| 17 | 357331667 | 3263.24 | not confirmed by the second product |
| 17 | 284992028 | 3266.59 | stellar variability at a data gap |
| 20 | 126232432 | 2544.65 | background excursion, one cluster in Sector 45 (BTJD 2541-2548) |
| 20 | 139193533 | 2547.79 | background excursion, the same cluster |
| 20 | 367519171 | 2546.25 | background excursion, the same cluster |
| 20 | 171522897 | 2541.54 | background excursion, the same cluster |
| 20 | 139203038 | 1863.32 | background excursion, one-hour spike |
| 20 | 43106338 | 2528.90 | background excursion |
| 20 | 367518654 | 2597.88 | stellar variability |
| 20 | 361980695 | 2591.62 | background excursion |

**Eclipsing-binary side report.** Campaigns 17 to 20 gave 41 eclipsing-binary candidates (`docs/reports/p3-eb-candidates.md`), against one or two per earlier campaign. These four fields lie in the ecliptic band (|β| < 20°, `[field_rule] min_abs_ecl_lat_deg`), and the excess is most likely noise from it (scattered light and moving objects), not 20 times more binaries. From code `e82f712`, the side report writes each event's ecliptic latitude (`ecl_lat_deg`) and whether it lies in the band (`in_ecliptic_band`), and counts them, so the excess can be read per field. The campaign 20 report did not finish with `3c9ee73`. It failed on an empty list ("Can only use .str accessor with string values"); that is fixed in `e82f712`, with a test.

## Part D. Follow-up of TIC 28245562: pre-registration (2026-12-19, written before any result was computed)

### D1. Why this star, and what was known

TIC 28245562 (campaign 18) is the survivor that came through the vetting best (`vetting@ef08fcd` on TIKE, Part E): one event at BTJD 3630.68 in Sector 85 (TESS-SPOC), 8.1 ppt, 3.8 h. T1 passed (centroid 1.0 arcsec, 0.8 sigma from the target). T3 gave a radius of 1.39 (+2.35/−0.30) R_Jup with P(grazing) 0.60. T2 left one Gaia DR3 neighbour not ruled out: Gaia DR3 299142174359616384, 14 arcsec away, ΔG +3.20, needing 16 %. T6 did not reach SIMBAD. TIC: Teff 5733 K, R 1.12 R☉, density 0.72 solar. These are the operator's values from TIKE. When this part was written, nothing else about the star had been queried or read on this computer: no light curve, sector list, archive, PRF or catalogue. The levels are in `configs/exploratory.toml [followup]`, committed with this text; the levels of `[vetting]` are reused where named.

The step asks four questions. Does TESS show a second event? Which periods do the data still allow, and how likely is each? Do ground or space archives see the event, and how deep could they see? Is the dimming on the target or on the 14-arcsec neighbour? It adds the catalogues for both stars, and a draft ExoFOP row for the operator to review. It names no planet and calls nothing confirmed. Label: **exploratory, validation incomplete**.

### D2. F1: every TESS observation, and a second event

- **What exists.** The MAST light-curve files of the star: SPOC 2-min and 20-s (mission products), TESS-SPOC, QLP and TGLC (HLSPs). The FFI sectors that TESScut serves. The sectors the official pointing tool `tess-point` (0.9.5.post1, MIT licence, released 2026-09-10; pointings for Sectors 1 to 134) puts the star on silicon, with dates from the HEASARC sector table read at run time. A sector with FFIs and no light-curve file gets a TESScut light curve: the vetting's cutout and background (Part B), a circular aperture of 2.0 pixels around the target, normalised by its median, nonzero quality flags dropped. QLP from Sector 94 on is TGLC photometry (CONVENTIONS): such a pair counts once.
- **Times covered.** Each light curve on its own (product by product, sector by sector). Windows of T14 every T14/4, measured as in Part B: median good flux between 1 and 3 T14 from the centre, minus the mean good flux within T14/2. A window counts when at least half of T14 holds good cadences. A time is **covered** when the window there is shallower than the event depth d0 by more than 3 errors. That is the rule by which T4 excludes a period, so a covered time is one where an event like this one would have been seen. d0 and T14 are the event's, measured the same way on the searched product.
- **A second event** is a window at least 1 T14 from the known event whose depth reaches 7 times its error. It **matches** when its depth agrees with d0 within 3 errors and its depth over a window of 2 T14 agrees with d0/2 within 3 errors (a dip that lasts T14, not longer). Windows within 1 day are one event. A matching event is listed with its figure for reading by eye, and the duo's period list (separation / n, as T4) is computed for it; it is not taken as the period without that reading.
- **Reported:** every sector with its camera, CCD, products and cadence; the covered days per light curve; every event found, matching or not; the future sectors with dates.

### D3. F2: the periods the data allow

- **The duration and density.** The event is fitted again as in T3 (same model, priors, sampler and seed), keeping the posterior samples. The period samples are the periods that the T14, the impact parameter and the TIC density allow for a circular orbit, under the log-uniform prior from 1 to 3,000 d. This is the "period from the duration" with the b posterior folded in.
- **The grid.** Log-spaced from 1 to 3,000 d, with a step in ln P of 0.25 T14 / span, where span is the longest time between the event and any datum used. Between neighbouring grid periods a predicted time then moves by at most a quarter of T14.
- **Excluded by TESS:** a grid period is excluded when any predicted time t0 + nP (n ≠ 0) falls on a covered time (F1).
- **Reported:** the allowed ranges (maximal runs of allowed grid periods), each with its bounds, the posterior mass in it as a fraction of all samples, and the same renormalised over the allowed ranges. Ranges under 1 % of the mass are counted together. Also reported: the mass TESS excludes, and the T14 each range implies at b = 0 (as T4).

### D4. F3: ground and space archives

- **Archives**, all free and without an account or key: SuperWASP DR1 (Butters et al. 2010, A&A 520, L10; Crossref 10.1051/0004-6361/201015655) from its public archive at CERIT. ZTF light curves from IRSA's light-curve API. ASAS-SN Sky Patrol V3 HTTP API (the V2 service and its client were retired on 2026-12-01; the V3 API answers anonymous requests). Gaia DR3 epoch photometry from the ESA archive (DataLink, through `astroquery.gaia`; it exists only for sources published as variable). Gaia DR4 epoch photometry served by Sky Patrol V3 for the same star (Gaia DR4 is public at the ESA archive since December 2026). **ATLAS forced photometry is not used:** its server needs registration and sign-in, and CONVENTIONS allows only sources without accounts or keys.
- **Which light curve.** The archive's object nearest the target's Gaia DR3 position within 5 arcsec (SuperWASP: 10 arcsec, its pixels are 13.7 arcsec). Gaia by source ID. Every archive aperture also holds part of the neighbour's light (1/19 of the target's at ΔG 3.2), which dilutes a dip on the target by about 5 %. This is reported, not corrected.
- **Times** to BJD_TDB: ASAS-SN gives BJD_TDB; SuperWASP and ZTF give HJD (UTC); Gaia gives BJD(TCB) − 2455197.5. Converted with astropy at the star's position.
- **Points.** ZTF: `catflags` 0. ASAS-SN: `quality` 0 and `detected` 1. SuperWASP: every point served. Gaia: G-band transits not rejected by photometry or variability processing. Flux is normalised by its median per group (camera or field, filter, aperture). The error per point is the robust scatter of its group (1.4826 × MAD), not the catalogue error.
- **Folding.** For every grid period, the good points within T14/2 of a predicted time are averaged with inverse-variance weights. The error is σ/√N times the red-noise factor β of Pont, Zucker & Queloz (2006, MNRAS 373, 231; Crossref 10.1111/j.1365-2966.2006.11012.x), from bins of T14 in each group and never below 1. A period is **tested** with at least 3 such points. It is **excluded by the archive** when the mean is shallower than d0 by more than 3 errors. An **event is found** when the depth reaches 7 errors and agrees with d0 within 3. A found event is a lead for reading by eye, never a period.
- **The predicted times** carry the event's mid-time error and the grid step (at most T14/4). With 3 points needed in T14/2, a shift of up to T14/4 still leaves the window inside the dip.
- **Reported, per archive:** the time span and the number of good points. The **detection limit for an 8 ppt, 3.8 h dip**: the median over the TESS-allowed grid periods of 3 errors (the depth it would exclude), and the share of the TESS-allowed posterior mass where it excludes 8.1 ppt. Also reported: the periods it excludes and any event found, and the allowed ranges and masses after TESS and every archive together.

### D5. F4: the 14-arcsec neighbour, with the PRF

- **Data:** the Sector 85 TESScut cube of T1 (15 × 15 pixels), the same in-event and out-of-event cadences and background.
- **PRF:** the SPOC PRF models for Sector 4 on (MAST `models/prf_fitsfiles/start_s0004`, the README read 2026-12-19). For the cutout's camera and CCD, the 4 grid models nearest the target's CCD position are interpolated bilinearly, as the README prescribes (accurate to 1 to 5 %). A star's pixel values are the supersampled model (9 samples per pixel) read at 9 samples per pixel offset from the star, with bilinear interpolation, and normalised.
- **The model:** every Gaia DR3 source on the cutout (plus 2 pixels) no fainter than the target by more than 5 magnitudes. Positions from Gaia DR3, moved to the sector's epoch by their proper motions and placed through the cutout's WCS. One free flux per star, a constant background, and one common shift of all positions (within 1 pixel). The shift is fitted on the out-of-event mean image over the central 11 × 11 pixels, with each pixel weighted by the scatter of its cadences.
- **The shares:** with the shift fixed, the fluxes are fitted on the in-event and out-of-event mean images. Each star's drop is ΔF = F_out − F_in. The target's share of the dimming is s_t = ΔF_t / (ΔF_t + ΔF_n) and the neighbour's is s_n = 1 − s_t. Each star's own fractional depth ΔF/F_out is also given. **Errors:** the standard deviation over 200 bootstrap draws of the cadences (as T1). Added in quadrature: the largest change in s_n when the shift moves by 0.1 pixel along either axis.
- **Rule,** with σ the error of the shares (s_t + s_n = 1, so both have the same σ):
  - **On the target:** s_t > 3σ and s_n ≤ 3σ. The neighbour is excluded at 3 sigma: it can carry neither the dip nor a measurable part of it.
  - **Shared:** s_t > 3σ and s_n > 3σ. The neighbour is excluded as the only source but dims too, which a single transiting body does not do. Read as a warning.
  - **On the neighbour:** s_t ≤ 3σ and s_n > 3σ. Not a candidate.
  - **Not decided:** otherwise (σ above 1/3), or when ΔF_t + ΔF_n is not above 3 times its own error.
  - The reduced χ² of each fit is reported.
- **Cannot show:** a source within a fraction of a pixel of either star, or a dip shared between the two in a way the 0.67-pixel separation cannot split. The bootstrap error includes the second; the first remains.

### D6. F5: catalogues for both stars

For the target and the neighbour, each by its Gaia DR3 position:

- **SIMBAD:** CDS, then CfA, then IDIA, the first that answers. Objects within 3 arcsec (the stars are 14 arcsec apart). Object types read through `otypedef` as in Part B.
- **VSX** (VizieR at CfA) within 3 arcsec.
- **`tess_ebs`**, by TIC. The neighbour's TIC is the TIC entry nearest its Gaia position, within 2 arcsec.
- **Gaia DR3** by source ID: `vari_summary`, `vari_classifier_result`, and the non-single-star tables `nss_two_body_orbit`, `nss_acceleration_astro`, `nss_non_linear_spectro` and `nss_vim_fl`; from `gaia_source`, RUWE, `non_single_star`, `ipd_frac_multi_peak` and `ipd_gof_harmonic_amplitude`.

Reported as found. A known eclipsing binary on the neighbour, or an orbit solution on either star, is named in the summary. A mirror that does not answer is named.

### D7. F6: outputs and the draft ExoFOP row

- **Outputs:** `scripts/p3_followup.sh 28245562` writes `<data>/previews/followup@<commit>/28245562/`. It contains a one-page `followup.md`, the tables of each step, figures (light curves with covered times, the period ranges, each archive's folding, the PRF fit and its residuals) and `followup.json`, written last.
- **The draft row** `ctoi_draft.txt` uses the column list of ExoFOP's planet-parameter bulk-upload template (`templates/params_planet_YYYYMMDD_001.txt`, read 2026-12-19). It has `flag` `newctoi`, the target name left for the operator (the next free `TIC28245562.nn` on ExoFOP), the period blank, and these values from the F2 fit: the mid-time in BJD_TDB (BTJD + 2457000) and the depth in ppm (d0), each with its error; T14 in hours; impact parameter; Rp/R★; radius in Earth radii; fitted stellar density in g cm⁻³. The note says single transit, period unknown, and gives the label. **Nothing is submitted.** Two obstacles are written at the head of the file:
  - **ExoFOP's rules** (guidelines for community candidates, read 2026-12-19): a new community candidate needs a published, refereed paper and its URL, and a TESS candidate is considered by the TOI working group only with period, epoch, depth and duration all above zero. A single transit has no period.
  - **CONVENTIONS:** no candidate may be exported until the validation gate passes on the current code and configuration. Its last record failed (fold 1, `docs/reports/p3-gate-fold1.md`). The draft is written for review only, under `previews/`, with the gate's state read from its record.

### D8. What this cannot show

- A single transit gives no period. F2 and F3 narrow it; they do not measure it.
- The ground archives reach 8 ppt only on bright stars and over many nights. A limit is not a non-detection of a transit that the archive could not see.
- No test here separates a planet from a bound companion within a pixel. Radial velocities and high-resolution imaging, which this project does not do, would.

### D9. How the code carries out Part D (2026-12-19)

Written after D1 to D8 were committed (`6601895`) and before the record run. The code was tried on this computer with a scratch data folder, to find crashes; that trial is not the record and its numbers are not reported. The rules of D1 to D8 were not changed. These are the choices the code makes where D1 to D8 leave room:

- **The event.** t0 is the median of the F2 refit (T3's model, priors, sampler and seed). T14 for every window, fold, PRF cadence selection and red-noise bin is the event's T14 as D1 gives it (the TCE's, as Part B and T4 use). d0 and its error are the window depth at that t0 and T14 on the searched product (Part B's `event_depth`). The refit's T14 is reported beside it and is the draft row's duration. The draft row's depth is d0.
- **Products.** One light curve per sector and product. A sector with two products is scanned on each; the searched product, by the search's stitch priority (then SPOC 2-min, SPOC 20-s and TESScut), is the one the event's refit uses. SPOC mission files are PDCSAP flux normalised by its median, with nonzero quality dropped.
- **Sectors.** A sector is future when its start date in the HEASARC table is after the run date. A sector tess-point lists with no data at MAST is reported as such.
- **The neighbour.** The nearest Gaia DR3 neighbour that T2 left not ruled out, recomputed with T2's rule; for this star, Gaia DR3 299142174359616384.
- **Archives.** ZTF: every object within 5 arcsec counts as the star's (ZTF has one object per field, CCD quadrant and filter), each object a group. ASAS-SN: the V3 star nearest the position within 5 arcsec; its Gaia DR4 epochs are read from the same star's `gaia/photometry` (wide format: `bjd_tdb_g`, `g_flux`, `q_g` = 0). Gaia DR3 epochs: when the archive has none (a source not published as variable), the archive is reported as empty, not as failed.
- **TIC of the neighbour.** The TIC row nearest its Gaia position within 2 arcsec.
- **Archive points: cuts and the check** (`configs/exploratory.toml [followup]`). This rule was set after the trial, at the operator's request. The trial's archive figures showed bad epochs: ZTF points at relative flux 0.2, SuperWASP points from 0.1 to 2.3, and isolated scan spikes up to about 73 sigma. It is applied the same way to every period, and D4's tests and levels are unchanged. Each point keeps the first cut it fails, and `followup.md` gives the count per cut.
  - **ZTF** (The ZTF Science Data System Explanatory Supplement, v5.0, Masci et al. 2020). `catflags` 0: "If you demand perfectly clean extractions, we advise specifying catflags = 0" (§13.6, note 5). `chi` at most 4: "A recommended threshold for eliminating bad photometric measurements is chi > 4" (§13.6, note 10). Saturation: "The saturation limits lie within ~ 12.5 to 13.2 mag for all filters and CCD-quadrants" (§13.4, note 1). A saturated core flattens a dip and would exclude periods falsely, so a light curve whose median magnitude is brighter than 13.2 is dropped whole, not point by point: a per-point magnitude cut would select on the very fluxes being measured. Points fainter than the epoch's `limitmag` are also dropped. The trial's three points at 0.2 were one night (HJD 2459450) with `catflags` 0 and `chi` 7 to 8.
  - **SuperWASP.** The DR1 FITS light curve from CERIT's `download` link replaces the CSV, which has no flag column. The flux is TAMFLUX2, kept where FLAG is 32, the TAMUZ-corrected flux; at FLAG 0 the value is the uncorrected flux (Butters et al. 2010, §4.1). DR1 documents no saturation limit; the star (WASP magnitude 12.95) is not near any bright limit in that paper. Time is TMID / 86400 + 2453005.5 (HJD, their eq. 1). The camera is the first three digits of the image ID.
  - **ASAS-SN.** `quality` 0, as D4 has it. Of the thirteen warning bits of the V3 docs (flags.html), this drops all, which is stricter than their "Strict" preset (0x1F7F). Also `detected` 1 and a finite `limit` ("select rows with `detected` and `limit`", data-stars.html). Gaia DR4 epochs: `q_g` 0. Gaia DR3: not rejected (D4).
  - **Outliers.** Within each light-curve group, after the cuts, a point is removed when it lies further from the median than d0 plus 5 times the group's robust scatter. A point as deep as the event is therefore never removed for its depth alone.
  - **The check.** Each archive is folded twice on the whole grid: without the removed points, and with every removed point that has a positive flux. A period is excluded by the archive only when both folds exclude it, and an event counts only when both folds find it. `followup.md` gives, per archive, the TESS-allowed periods excluded or with an event only without the removed points, and only with them. So no period is excluded or detected only because points were removed.
- **Read-out.** Besides the ranges of D3 (those under 1 % of the allowed mass in one row), `followup.md` gives the allowed mass in period bands (1, 10, 30, 100, 300, 1,000 and 3,000 d). The bands decide nothing. The PRF figure shows the residual and the modelled difference only over the fitted pixels.
- **A service that does not answer** is named in `followup.md` with its error and the step goes on without it. Without PRF models, F4 reports "not decided" with that reason.

## Part E. Results of the vetting

The TIKE run (`bash scripts/p3_vetting.sh 171516986 28245562 176968859`, code `ef08fcd`) writes each star's `vetting.md` and `vetting.json` under `<data>/previews/vetting@ef08fcd/<TIC>/`. The operator's report for TIC 28245562, the values as given:

- T1 PASS: centroid 1.0 arcsec (0.8 sigma) from the target.
- T2: Gaia DR3 299142174359616384 (14 arcsec, ΔG +3.20, needs 16 %) not ruled out.
- T3: radius 1.39 (+2.35/−0.30) R_Jup, P(grazing) 0.60 (above 0.5: INCONCLUSIVE by the rule).
- T6: SIMBAD not reached.
- The event: BTJD 3630.68 (Sector 85, TESS-SPOC), 8.1 ppt, 3.8 h; TIC Teff 5733 K, R 1.12 R☉, density 0.72 solar.

The tables of the other two stars have not been brought back to this computer yet.

The code was tried on this computer, in a scratch data folder, on TIC 176968859 and TIC 171516986 (public data, 4 and 9 minutes). It ran every test to its verdict, and that trial found the Gaia DR2 identifier error of Part B. The trial's outputs are not the record and are not kept in the repository.

The secondary-eclipse error of T4 is the white-noise error of each window, as in Part A. In the trial, the depths at phase 0.5 of the excluded periods scatter beyond ±3 of these errors (down to −6.7), so a secondary near 3 to 4 sigma is within the noise of the light curve. The rule is unchanged; this is read with it.

## Part F. Results brought back, the follow-up, and the operator's readings (2026-12-19)

The TIKE outputs are now on this computer (`scripts/tike_pack_paper.sh`; list in `paper/TIKE-FILES.md`). The values below are as `vetting.json` and `followup.json` give them; the paper prints them through `paper/numbers.csv`.

- **TIC 171516986** (campaign 20, duo in Sectors 47 and 72): T1 PASS on both events (3.9 and 2.2 arcsec); T2 INCONCLUSIVE; T3 INCONCLUSIVE on both (radius 3.80 and 4.42 R_Jup, P(grazing) 0.95 and 1.00); T4 INCONCLUSIVE (9 of 680 periods allowed, 37.82 to 680.80 d; a secondary at 2 of them); T6 INCONCLUSIVE (SIMBAD not reached). Verdict: TCE, vetting inconclusive. Operator's reading: a grazing, likely eclipsing binary.
- **TIC 176968859** (campaign 19, Sector 50): T1 FAIL (centroid 29.2 arcsec, 37.5 sigma, on Gaia DR3 3657784162922325504); T5 FAIL (QLP 21.8 ppt against TESS-SPOC 10.0 ppt; the depth map peaks on that neighbour). Verdict: not a candidate; the dimming is on the neighbour.
- **TIC 28245562, a correction to Part E:** T2 lists two neighbours not ruled out, Gaia DR3 299142174359616384 (14 arcsec, needs 16 %) and Gaia DR3 299139146407206784 (104 arcsec, ΔG +5.11, needs 91 %). Part E gave only the first, from the operator's report.
- **Follow-up of TIC 28245562** (`followup@c2f18e5`): every number is in `followup.json`; the summary is its `followup.md`. The PRF fit puts the dimming on the target (share 1.00 ± 0.19). Its reduced χ² is about 614 out of and in the event: the shares rest on the misfit being common to both images.
- **The second dip, BTJD 3629.11** (Sector 85, TESS-SPOC, 6.05 ppt, 10.6 sigma, flagged "matching" by F1): the operator reads it as an orbit-start ramp, not a second transit. It lies 0.8 h after the first cadence of its orbit (the event's `orbit_days_from_start` gives the orbit's start), inside the 6 h the search trims after each orbit start (`configs/detrend.toml [masks] edge_trim_hours`); F1's scan does not trim.
- **The gate refused** in the follow-up for a technical reason: the code on TIKE is unpacked from `git archive` and had no `.git`, so the tree hashes could not be computed. Fixed in `8b60696`; the gate's last verdict is still fold 1, failed.
- **Arrays behind the figures:** from `28e6156` the follow-up also writes `posterior_samples.parquet`, `period_grid.parquet`, `prf_images.fits` and `prf_bootstrap.parquet` (golge.followup.arrays). The run of `followup@c2f18e5` predates them. TIC 28245562's follow-up was run again on TIKE with `28e6156` (`followup@28e6156`, 2026-12-19, 1,677 s) and brought back: every result in `followup.json` is the same as in `followup@c2f18e5` (one matching event, 35.3 % of the period mass excluded by TESS and 36.0 % with the archives, F4 on the target), and the shares recomputed from the saved samples and grid equal the reported ones. Only the gate's reason changed: it now refuses because no gate record exists, not because the install is not a git checkout, which confirms the archive-install fix on TIKE. The paper reads this run; its PRF, period and archive figures are drawn from the saved arrays.
