# GÖLGE

Searches TESS full-frame-image light curves of faint, never-targeted stars for long-period single transits and for duo transits whose two events lie years apart.

[![CI](https://github.com/SpaceEngineerSS/golge/actions/workflows/ci.yml/badge.svg)](https://github.com/SpaceEngineerSS/golge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25426525.svg)](https://doi.org/10.5281/zenodo.25426525)

> **Status: every result published so far is exploratory, validation incomplete.** That covers campaigns 1 to 20 and the survey paper. Nothing found here is a vetted candidate, and nothing is called a planet.
>
> Version 2 of the validation gate passed on 28 December 2026 on its last fresh fold ([report, Part B](docs/reports/p4-gate-v2-proposal.md)), after version 1 had failed on fold 1 ([report](docs/reports/p3-gate-fold1.md)). It applies to campaigns run after that date, not to earlier results. Its limits: 48 of 52 expected-detectable objects were found, but the fitted errors were tested on only 7 to 11 single-event fits and may be too small for the radius ratio and the duration; duos were tested only with injected signals; periods from the periodic fitter are not validated.

## The question

A planet on an orbit of months to years transits once per TESS sector at most, often once in the whole mission. Searches built for periodic signals miss these events, and most published single-transit searches use the stars TESS observed at 2-minute cadence. GÖLGE asks what long-period transits remain in the full-frame images of stars that were **never** given a 2-minute or 20-second slot (10 ≤ Tmag ≤ 13.5), with baselines of several years, and how many it could have found if they were there.

It searches campaigns of about 2,000 such stars per sky field, keeps every threshold in `configs/` with its source, measures its own completeness by injecting synthetic transits, and pre-registers every rule before the data it judges are read.

## The pipeline

```mermaid
flowchart TD
    A["Select<br/>FFI-only stars, 10 ≤ Tmag ≤ 13.5,<br/>multi-year baseline (TIC, MAST)"] --> B["Fetch<br/>QLP and TESS-SPOC<br/>light curves (MAST HLSPs)"]
    B --> C["Cotrend and detrend<br/>SysRem bases per CCD-sector (QLP),<br/>biweight window"]
    C --> D["Search<br/>single events, duo pairs,<br/>periodic signals"]
    D --> E["Promote<br/>false-alarm rate from<br/>null realisations"]
    E --> F["Triage<br/>pre-registered rules, in order"]
    F --> G["Second look<br/>and eclipsing-binary report"]
    F --> H["Vetting T1-T7<br/>pixels, neighbours, fit,<br/>periods, catalogues, binarity"]
    H --> I["Follow-up F1-F6<br/>all TESS data, period limits,<br/>archives, PRF fit"]
    J["Injection and recovery<br/>(synthetic)"] -.-> F
    K["Validation gate<br/>(literature objects, sealed folds)"] -.-> L["Export<br/>refused unless the gate<br/>record holds"]
    I -.-> L
```

## Results so far

All of these are exploratory; each line links to the report that holds its numbers.

- **Sensitivity.** On recovered and promoted injected transits, the triage in force keeps 1,439 of 2,597 (55.4 %), and 1,439 of 1,873 (76.8 %) for companions of at most 2 Jupiter radii ([triage recovery](docs/reports/p3-triage-recovery.md)).
- **Survey.** 37,666 FFI-only stars were searched in 19 campaigns: 1 and 2 on the development machine, 4 to 20 on TIKE (2,000 stars each, except 1,667 in campaign 14, and 1,999 in campaign 15, where one star was dropped because its QLP file in the archive is truncated). Campaign 3 drew 2,000 stars and was fetched, but its search never ran (counts from each campaign's `selection.parquet` and `search_status.parquet`; fields in the [fields report](docs/reports/p3-campaign-queue-fields.md)). The second look reads what the triage removes by its edge and same-time rules ([second look](docs/reports/p3-second-look.md)). Apart from the three vetted stars below, every survivor read so far was a false positive: background excursions, orbit-start ramps, events shared by many stars at the same time, stellar variability and eclipsing binaries. The paper gives the counts per campaign.
- **Eclipsing binaries.** A side report lists eclipsing binaries the triage sets aside that no catalogue knows ([report](docs/reports/p3-eb-candidates.md)).
- **Vetting.** Three survivors of campaigns 17 to 20 were vetted with pre-registered tests ([report](docs/reports/p3-vetting.md)). TIC 171516986 reads as a grazing, likely eclipsing binary; the dimming of TIC 176968859 is on a neighbour; TIC 28245562 passed the centroid test with one event in Sector 85.
- **TIC 28245562.** A follow-up (Part D of the same report) gathers every TESS observation, the periods the data still allow, the ground and space archives and a PRF fit of the star and its 14-arcsec neighbour. Gaia DR4, read after a review of the paper, gives the star a single-lined spectroscopic orbit of 95.0 days with a companion of at least 0.30 solar masses. The dip is most likely an eclipse of this binary, probably an occultation. Under the pre-registered rules its vetting stays inconclusive, and it is not presented as a planet candidate.

**Second stage (campaigns 21 to 108, December 2026).** 119,107 more stars were searched under [pre-registration 2](docs/preregistration-2.md) and the passed gate, 156,773 in all ([campaign plan](docs/reports/p4-campaign-plan.md)). Its candidates are reported with the next paper. What is public already:

- **How many planets this search finds.** One made-up planet in each of 6,000 stars: 47 % of those of 1.2 to 2 Jupiter radii are found and 21 % kept by the triage; 24 % and 13 % for 0.6 to 1.2 ([planet recovery](docs/reports/p4-planet-recovery.md)).
- **Rules added on the way**, each committed before it was run and with what was known at the time: a joint shape test for repeating dips, which failed its first test and passed the second ([joint fit](docs/reports/p4-joint-fit.md)); a second reading of the stars that only the repeating rule removed, which brings back about two thirds of the made-up planets lost to that rule ([report](docs/reports/p4-repeating-stars.md)); a mass limit from Gaia DR4 epoch velocities ([report](docs/reports/p4-velocities.md)).

The survey paper (`paper/`) gives every number from the pipeline's own files.

## Install

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required.

```bash
git clone https://github.com/SpaceEngineerSS/golge.git
cd golge
uv sync --frozen
uv run golge info
```

`golge info` prints the versions, the data directory and the configuration hash. Data go to `GOLGE_DATA_DIR`, or to the platform user cache directory when it is unset; keep it outside the repository.

On Linux, including STScI's TIKE, `scripts/linux_install.sh` installs the locked versions with uv's own Python:

```bash
uv sync --frozen --python 3.12 --python-preference only-managed
```

## Run

One command per stage; [docs/reproducibility.md](docs/reproducibility.md) lists them all with their outputs and run times.

```bash
uv run golge sync-known                   # known-object tables (TOIs, CTOIs, Exoplanet Archive, TESS EBs)
GOLGE_QUEUE_ENABLED=1 bash scripts/p3_campaign_continue.sh 18   # one campaign: select, fetch, bases, search, reports
bash scripts/p3_vetting.sh 28245562       # pre-registered vetting of one survivor
bash scripts/p3_followup.sh 28245562      # follow-up of one vetted single event
```

The campaigns of this survey ran on [TIKE](https://timeseries.science.stsci.edu/), STScI's time-series JupyterHub, with permission from the MAST help desk (ticket INC0228902); see [docs/tike.md](docs/tike.md).

## Pre-registration

Every rule that judges data is written down and committed before those data are read: the triage rules, the second look, the vetting tests and the follow-up. A rule set after results were seen says so and why. [docs/preregistrations.md](docs/preregistrations.md) lists each one with its commit and date, and the commit history is the record.

## Documentation

- [docs/](docs/README.md): reports, architecture decisions, pre-registrations, glossary.
- [CONVENTIONS.md](CONVENTIONS.md): the rules every change follows.
- [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md).

## How to cite

Cite the software through [CITATION.cff](CITATION.cff) (GitHub shows a "Cite this repository" button) or its Zenodo DOIs:

- every version (concept DOI, resolves to the latest): [10.5281/zenodo.25426525](https://doi.org/10.5281/zenodo.25426525);
- version 1.0.0: [10.5281/zenodo.25426526](https://doi.org/10.5281/zenodo.25426526).

The survey paper is on Zenodo: version 2, [10.5281/zenodo.25448886](https://doi.org/10.5281/zenodo.25448886), built from commit `e41befc`; version 1, [10.5281/zenodo.25426569](https://doi.org/10.5281/zenodo.25426569), superseded by version 2; every version: [10.5281/zenodo.25426568](https://doi.org/10.5281/zenodo.25426568). Both are built from [paper/](paper/). Cite the data providers as [NOTICE](NOTICE) lists.

## AI assistance

The code, the analysis scripts and much of the documentation were written with AI tools. The author checked every result, figure and reference and takes full responsibility for the content.

## Licence

MIT, Copyright (c) 2026 Mehmet Gümüş ([LICENSE](LICENSE)). Two dependencies, batman-package and leo-vetter, are GPL-3.0; they are installed separately from PyPI and not vendored. Third-party licences and data terms: [NOTICE](NOTICE).

Author: Mehmet Gümüş, independent researcher, ORCID [0009-0005-2847-2004](https://orcid.org/0009-0005-2847-2004), [github.com/SpaceEngineerSS](https://github.com/SpaceEngineerSS), spacegumus@gmail.com.
