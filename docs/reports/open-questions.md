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
