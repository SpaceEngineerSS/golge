# Open questions for the operator

Raised during autonomous work; nothing here has been decided or applied.

## Validation gate (P3.1-P3.3 code, branch `p3-gate`), raised 2026-11-14

The gate code is written and tested on synthetic data only. `configs/validation.toml` has `provisional = true`, and the code refuses to freeze the gate sample or run the gate while it is set. These values are placeholders that need your decision before the freeze (after the pipeline-final review):

1. `[gate] min_detection_fraction = 0.8`: the minimum recovered fraction of expected-detectable gate objects.
2. `[gate] min_duo_containment = 0.9`: the minimum fraction of duo test cases whose literature period survives our alias pruning.
3. `[duo_cases] min_cases = 10`: below this many duo test cases, the duo test is reported as a limitation.
4. Limb-darkening priors for the minimal fits: the plan names the Claret (2017) TESS tables through the catalog adapter. The fit code takes the priors as input and does not read any table yet; the source and its verification are still to be added.
5. Injection model: the injections reuse the t0_err calibration's batman transit with its fixed limb darkening (u = 0.4, 0.2). Confirm, or name star-dependent coefficients.

## Background-coincidence flag (branch `p3-gate`), raised 2026-11-14

6. The flag uses k = 10 with the 6 h margin, the loosest candidate of the ADR 0004 mask rule, because a flag removes no cadence (rationale in `configs/search.toml [background_flag]`). This is a new vetting threshold, not a change to the pre-registered mask rule; confirm or set another.

## URGENT: the main repository was set to bare by my test (raised 2026-11-14T13:15Z)

At 11:27:49Z a new test in `tests/unit/test_validation.py` (branch `p3-gate`) ran `git init` in a temporary directory while pytest ran inside the pre-commit hook. The hook exports `GIT_DIR`, so `git init` re-initialised the main repository and set `core.bare = true` in `C:\Users\mehme\Desktop\golge\.git\config`. Since then git refuses to work in the main checkout ("this operation must be run in a work tree"). Nothing else in the config changed, and no commit, branch or file was lost; the worktrees still work.

I did not restore it: changing git configuration is yours (the auto-mode check refused it too). To restore, run in the main checkout:

    git config --file .git/config core.bare false

Until then, commits in the main checkout fail. That includes the chain's own commit in step a03 (adoption on an ADR 0005 pass), many hours away; everything before a03 needs no git. The supervision log and this file stay uncommitted until then.

The cause is fixed on `p3-gate`: the test and `golge.validation.gate.tree_hash` now drop every inherited `GIT_*` variable, with a regression test that sets `GIT_DIR` to another repository and checks it is untouched.

## Answers (operator, 2026-11-15)

- Main repository: `core.bare` restored to false by the operator; main takes commits again.
- 1 to 3 (gate values): minimum detection fraction 0.8, minimum duo containment 0.9, minimum duo test cases 10: approved. To be recorded with their rationale in `configs/validation.toml` before any gate sample is frozen.
- 4 (fit limb darkening): Claret (2017) TESS-band coefficients per star, from Teff, log g and [Fe/H] through the catalog adapter, as planned for P5. Required before the gate.
- 5 (injection limb darkening): not the fixed (0.4, 0.2); the same per-star Claret (2017) coefficients as the fits, so injection and recovery share one limb-darkening model.
- 6 (background flag): k = 10 with the 6 h margin approved; a vetting flag only, which removes no data, so inclusiveness is right. Its use is decided in P4.
- Merges: `p3-confirm` and `p3-gate` go into main only after the pipeline-final review report, through the gate.

## Limb darkening (raised 2026-11-15T00:30Z)

7. The Claret (2017) table cannot be fetched or verified yet: CDS (cdsarc.cds.unistra.fr and vizier.cds.unistra.fr) refused connections or served "Page unavailable" on 2026-11-15; the CfA VizieR mirror had no copy at the path tried. The reference and the VizieR identifier J/A+A/600/A30 are tagged UNVERIFIED in `configs/validation.toml [limb_darkening]`, and the table reader is not written (no column layout from memory). I retry CDS at each supervision check. Everything else is in place on `p3-gate`: a grid model, per-star coefficients in the injections through the fits' batman model, fit priors centred on the same coefficients, and the TIC's `logg`, `MH` (names checked on a TIC v8.2 row). `provisional` stays true until the reader is done.
8. Two values I proposed in `[limb_darkening]` need your decision: `prior_sigma = 0.1` (width of the Gaussian priors on u1, u2) and `teff_scale = 1000` K (interpolation axis scale). Also: [Fe/H] missing in the TIC (often) is taken as solar and marked as assumed.
