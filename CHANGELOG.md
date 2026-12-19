# Changelog

All notable changes to GÖLGE are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html). A change to a rule that judges data is also recorded in [docs/preregistrations.md](docs/preregistrations.md) with its commit.

## [Unreleased]

## [1.0.0] - unreleased

The first public release: the code and records of the exploratory survey of TESS full-frame-image light curves for long-period single and duo transits. Every result is labelled "exploratory, validation incomplete"; the validation gate has not passed.

### Added

- Star selection: FFI-only stars with 10 ≤ Tmag ≤ 13.5 (campaigns; the general selection allows 10 to 16) and a multi-year baseline, per sky field (`golge select`, `explore-select`).
- Light-curve fetch and normalisation of QLP and TESS-SPOC high-level science products, with an indexed fast path and a capped raw-file cache (ADR 0006).
- Cotrending of QLP light curves with SysRem bases per CCD-sector, adopted after the confirmatory test of ADR 0005, and biweight detrending.
- The search for single events, duo pairs and periodic signals, with promotion by false-alarm rates from null realisations.
- Campaigns that run resumably in a chain, from selection to the reports, on Windows and Linux, including STScI's TIKE (`scripts/p3_campaign_continue.sh`, `scripts/p3_campaign_series.sh`).
- The triage with ordered, pre-registered rules, its calibration, and its sensitivity measured by injection and recovery (`scripts/p3_triage_recovery.sh`).
- The second look at events the triage removes, and the report of eclipsing-binary candidates no catalogue knows.
- Pixel-level vetting of survivors, tests T1 to T6 (`scripts/p3_vetting.sh`), and the follow-up of one single event, steps F1 to F6, with a PRF fit and ground and space archives (`scripts/p3_followup.sh`).
- The validation gate on sealed folds of known objects, which export requires (`golge export-candidates`). An install unpacked from a `git archive` now hashes like a checkout of the same commit, so the gate can run on TIKE.
- Documentation: reproducibility, pre-registrations, glossary, TIKE, release steps; community files, issue forms and CI on pull requests and manual runs.
- The survey paper (AASTeX v7) and a research note in `paper/`, built with `make` from a generated numbers table and one script per figure; every number and figure is read from the pipeline's files.

### Changed

- Development Status is "4 - Beta" (it was "3 - Alpha").
- A kit made from a detached checkout names a branch that holds its commit (main first) and says `detached=yes` in `ARCHIVE_COMMIT`; before, the branch field was empty.
- The licence is MIT (it was BSD-3-Clause before the release). Third-party terms are in `NOTICE`.

### Fixed

- A masked pass that finds no dip near a single event (best box with SNR ≤ 0) is reported as a failed measurement; the TCE keeps its search-pass values. Before, the least negative box was kept as the measurement ([report](docs/reports/p3-masked-pass-sign.md)).

### Removed

- Work-in-progress fitter diagnosis tools (`scripts/wip_fit_dev/`); they remain in the git history.

### Known limitations

- The validation gate failed on fold 1 ([report](docs/reports/p3-gate-fold1.md), [post-mortem](docs/reports/p3-gate-fold1-postmortem.md)), so no candidate can be exported.
- Campaigns 1 to 20 ran before the masked-pass fix and were not run again: their tables keep six single events and at least two duos whose masked pass found no dip, among them one triage survivor ([report](docs/reports/p3-masked-pass-sign.md)).
- batman-package and leo-vetter are GPL-3.0 dependencies, installed separately (`NOTICE`).

[Unreleased]: https://github.com/SpaceEngineerSS/golge/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/SpaceEngineerSS/golge/releases/tag/v1.0.0
