# Resume note (paused 2026-11-16 09:30Z, operator break)

Every golge chain and process was stopped at a clean point; nothing completed was lost. The repository is clean at the commit holding this note (main). Data: `%LOCALAPPDATA%\golge\Cache` (GOLGE_DATA_DIR unset).

## Where each chain stopped

**`scripts/p3_bases_chain.sh`**: gate and injection bases, option (a).
- **Stopped in run 10, inside the first CCD-sector's draw.** MAST was failing ("RemoteServiceError"); nothing had been written since the run started (09:21:53Z). It was running code `cb04099`.
- **Decided so far:** 1 of 364 needed CCD-sectors, 15-2-3. It got no basis: retention was not measurable (0 injections, a 30-min sector).
  - Pending: 339 (`<data>/campaigns/cotrend/gate_bases/needs.parquet`).
  - The 21 that already had a basis and the 3 the adoption run left uncotrended are not rebuilt.
- **Left in place:** `campaigns/cotrend/gate_bases/run.lock` (pid 30492, now dead). The chain moves a stale lock aside on start (`stale_locks/`), as designed.
- **Atomic writes:** tiles, the header lookup, cached files and compact tables are written atomically, so no partial file was left.
- **Exit condition:** the chain loops `golge gate-bases` until no CCD-sector is pending and the marker `runs/p3_gate_run/i03_fetch.done` exists.

**`scripts/p3_gate_run_chain.sh`**: gate and injection fetch, then the search rounds and the gate.
- **Stopped while waiting between attempts of `r02_gate_fetch`.** No step was running. The last attempt failed on MAST at 09:07Z ("no response ... RemoteServiceError"). It was running code `5f27b89`.
- **Done:**
  - `r01_gate_prepare`: fold 0, 394 stars, 410 objects, hash checked.
  - Inside `r02`: Gaia DR3 match of all 394 stars through ARI (ESA timed out), and the TGLC target lists. 38 of 394 stars fetched; all their tables are readable.
- **Pending:**
  - the rest of `r02_gate_fetch`, which resumes per star;
  - `i01_select` (injection stars) and `i03_fetch`;
  - the search rounds, `g10_evaluate` (fold 0 gate) and the injection rounds.
- **No gate or injection search has run.** No gate result exists, and no gate attempt is logged.

**Other runs.** All done:
- the alias check after the cross-product rule (`runs/p3_alias_xprod.log`, DONE);
- the retention prune and plan;
- the gate pool v2 chain.

## How to resume

1. **Do the pending fix first** (next section) and commit it through the hook. The run chain's search rounds must not start before it.
2. **Start each chain once, from the repository, detached** (PowerShell; parent outside the session). Start the bases chain, wait until `runs/p3_bases.log` shows its START line, then start the run chain: two chains creating the same frozen copy at once lose a race.

   ```powershell
   Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && scripts/p3_bases_chain.sh'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
   Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && scripts/p3_gate_run_chain.sh'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
   ```

   - Each chain freezes the commit it starts at into `<data>/code/<commit>` and runs from that copy.
   - Done steps (`.done` markers) are skipped, and stale locks are moved aside.
   - The run chain at the current commit includes the search rounds and the gate evaluation.
   - Night mode is used for the compute steps, under the measured-memory rule.
   - Verify for 10 minutes after the launch.
3. **Logs:** `<data>/runs/p3_bases.log`, `<data>/runs/p3_gate_run.log` (one line per step or round), and `<data>/runs/mast_slots.log` (the shared MAST limit's audit, 3 slots).

## P3 state

**Done (committed, gate green):**
- P3.0: the pipeline is final.
  - Two-tier promotion, t0 inflation, TGLC k 12.
  - Claret 2017 limb darkening (ATLAS at and above 4500 K, PHOENIX-COND below).
  - Cotrending adopted (ADR 0005 PASS).
  - Uncotrended QLP thresholds pre-registered: duo 34.0; singles not promoted.
  - Cross-product alias pruning pre-registered (`bcc736f`).
- P3.1: the gate pool v2 is frozen (1,221 objects; folds of 410, 407 and 404; the FFI-only rule dropped for the gate only, ADR 0001 amendment).
- ADR 0006: data retention. 57.4 GB of raw FITS deleted after verification; streaming and the 20 GB raw budget merged.
- One MAST limit across processes (3 slots, `cb04099`, audit fixed in `bcc736f`).
- The code for the gate and injection runs:
  - `gate-prepare`, `gate-bases`, `gate-fetch`;
  - `injection-select`, `injection-fetch`, `injection-run`;
  - `gate-search`, `injection-search`;
  - `gate-evaluate`, which refuses before every fold 0 star is searched.
- Pre-registered gate details (`configs/validation.toml`): matching 0.5 durations; alias tolerance 0.01; epoch coverage 0.7; noise window 3.4 d; the uncotrended expected-SNR threshold; the injection selection.
- Reports:
  - `p3-host85-development-case.md`;
  - `p3-product-depths.md`, with the product depth ratios and the QLP Sector 94+ proposal;
  - `gate-cotrending-options.md`.

**Pending, in order:**
1. **The duo consistency fix (below).** It comes before any gate search.
2. Bases for the remaining 339 CCD-sectors (network-bound, 40–57 h of MAST and AWS at normal rates; MAST was degraded at the stop).
3. Gate fetch (356 stars left), the injection selection and fetch.
4. The searches in rounds as CCD-sectors are decided, then the fold 0 gate evaluation and report (`gate-evaluate --fold 0`), with the detection statistic split by QLP cotrending category. Injection-recovery: the completeness maps.
5. Then stop at the fold 0 gate report, as instructed.

## Pending item, not yet done: fix the duo consistency test (before any gate search)

- **The test.** It allows only `[duo] cross_product_depth_frac` (0.1) between products. Measured depths differ by more:
  - QLP Sector 94+ / TESS-SPOC 0.748 (0.692–0.885);
  - TGLC / TESS-SPOC 1.164 (1.141–1.193).
- **The risk.** True cross-product duos may fail the test and never form.
- **The fix.**
  - Compare the two events' depths after carrying them to one product with `[aliases] product_depth_scale`, at the permissive end of each interval (the end that brings the two depths closer).
  - Keep the 0.1 term in quadrature.
  - Pre-register the rule in `configs/search.toml` with its evidence, and add tests, including a TESS-SPOC + QLP Sector 94+ duo of one transit depth that the current test rejects.
- **Then:** rerun the alias development check (`scripts/p3_alias_xprod.sh` pattern) and report it as information.

## Open decisions (operator)

1. **QLP Sector 94+ dilution correction.** Proposed, not applied (`p3-product-depths.md`): about 0.75 of TESS-SPOC depth, from 4 stars. A better measurement needs stars outside the development set.
2. **TGLC aperture_flux depths about 16 % deeper than TESS-SPOC (66 stars).** The cause (over-subtracted neighbours, or the level normalization) is not established.
3. **P5 open item: radii must account for product-specific depth scales.** Depths from QLP Sector 94+ (about 0.75) and TGLC (about 1.16) differ from TESS-SPOC. A radius fitted from one product's depth, or from several products together, carries that scale. The P5 fits must model or correct it, and report which.
4. **Earlier open items stand.** See `open-questions.md`: the background-coincidence flag's use in P4; the cotrending bases question, now answered with option (a).
