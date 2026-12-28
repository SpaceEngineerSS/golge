# Glossary

**BTJD.** Barycentric TESS Julian Date: BJD_TDB − 2457000.

**Campaign.** One sky field and its draw of about 2,000 FFI-only stars, run through select, fetch, bases, search and the reports (`configs/exploratory.toml [fields.campaign-N]`).

**Candidate.** The third detection stage: a TCE that survives the triage and the reading of its figures. A **vetted candidate** has also passed the vetting tests. Neither is called a planet, and this project claims no confirmation.

**CCD-sector.** One TESS sector on one camera and CCD: the unit for which cotrending bases are built.

**Cotrending.** Removing the signal that stars on the same CCD-sector share, by fitting a basis built from many stars there (SysRem; ADR 0004 and 0005).

**Duo transit.** Two transit-like events of matching depth and duration on one star, usually years apart, with no event between them where data exist. Its period is the separation divided by an integer; the data allow only some of these aliases.

**Edge rule.** A triage rule that sets aside an event too close to the start or end of an orbit, where scattered light and ramps are common.

**Exploratory.** The label of every result of campaigns 1 to 20 and of the survey paper: "exploratory, validation incomplete". The validation gate passed only afterwards, on 2026-12-28, and with limits ([Part B](reports/p4-gate-v2-proposal.md)).

**FAR.** False-alarm rate: how often the search finds an event of a given strength in null realisations of the same star's data.

**FFI-only star.** A star never observed at 2-minute or 20-second cadence in any sector; TESS saw it only in its full-frame images.

**Fold.** One sealed part of the validation-gate sample. A fold is used once; a changed parameter moves to the next fold.

**HLSP.** High-level science product at MAST. The survey reads QLP and TESS-SPOC light curves; the code can also read TGLC.

**Promotion.** Turning a search detection into a TCE when its false-alarm rate is low enough.

**PRF.** Pixel response function: how the light of one star spreads over TESS pixels. A PRF fit of several stars splits a dimming between them.

**QLP, TESS-SPOC, TGLC.** Light-curve products from TESS full-frame images: the Quick-Look Pipeline (MIT), the SPOC pipeline's FFI light curves, and the TESS-Gaia light curves (PSF photometry).

**Same-time rule.** A triage rule that sets aside an event that many stars on the same CCD-sector show at the same time.

**Second look.** A pre-registered reading of the events the triage removed by its edge and same-time rules, so that rules which remove real transits are noticed.

**Signal.** The first detection stage: anything the search returns.

**Single transit.** One transit-like event on a star, with no second event in the data.

**Survivor.** A TCE that passes every triage rule.

**T14.** The transit duration from first to fourth contact.

**TCE.** Threshold-crossing event: the second detection stage, a promoted signal.

**TIKE.** STScI's time-series JupyterHub (https://timeseries.science.stsci.edu), beside the MAST data, on which the campaigns ran ([tike.md](tike.md)).

**Triage.** The ordered, pre-registered rules that remove TCEs with a known non-planetary cause before anyone reads them.

**Validation gate.** The test the pipeline must pass on known objects in a sealed fold before any candidate may be exported (`configs/validation.toml`, ADR 0001).
