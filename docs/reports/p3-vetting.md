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
| Transit-like: vetted under Part A | 3: TIC 171516986 (campaign 20, duo), TIC 28245562 (campaign 18), TIC 176968859 (campaign 19) |
| Background excursion or scattered light at the event, stellar variability, or the event not seen in the second product | 16 |
| **All survivors** | **19** |

The operator gave the three readings of the other 16 as a group. The split between them, star by star, is in the survivor tables on TIKE and is not repeated here.

**Eclipsing-binary side report.** Campaigns 17 to 20 gave 41 eclipsing-binary candidates (`docs/reports/p3-eb-candidates.md`), against one or two per earlier campaign. These four fields lie in the ecliptic band (|β| < 20°, `[field_rule] min_abs_ecl_lat_deg`), and the excess is most likely noise from it (scattered light and moving objects), not 20 times more binaries. From code `e82f712`, the side report writes each event's ecliptic latitude (`ecl_lat_deg`) and whether it lies in the band (`in_ecliptic_band`), and counts them, so the excess can be read per field. The campaign 20 report did not finish with `3c9ee73`. It failed on an empty list ("Can only use .str accessor with string values"); that is fixed in `e82f712`, with a test.

## Part D. Results

To be written from the TIKE run (`bash scripts/p3_vetting.sh 171516986 28245562 176968859`). Each star's `vetting.md` and `vetting.json` are under `<data>/previews/vetting@<commit>/<TIC>/`.

The code was tried on this computer, in a scratch data folder, on TIC 176968859 and TIC 171516986 (public data, 4 and 9 minutes). It ran every test to its verdict, and that trial found the Gaia DR2 identifier error of Part B. The trial's outputs are not the record and are not kept in the repository.

The secondary-eclipse error of T4 is the white-noise error of each window, as in Part A. In the trial, the depths at phase 0.5 of the excluded periods scatter beyond ±3 of these errors (down to −6.7), so a secondary near 3 to 4 sigma is within the noise of the light curve. The rule is unchanged; this is read with it.
