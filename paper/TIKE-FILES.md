# Files the survey paper needs from TIKE

The paper is built only from files the pipeline wrote. Campaigns 1 to 3, the injection campaign and the triage recovery are on the development machine. Campaigns 4 to 20, the vetting and the follow-up exist only in the data directory on TIKE (`~/golge-data`). `scripts/paper_tike_files.py` lists the files below, and `scripts/tike_pack_paper.sh` packs them into `~/golge-paper.tar.gz`. Both only read. Paths are relative to the data directory.

## Per campaign (`campaigns/campaign-<N>/`)

These give the star counts, magnitudes, fields, sectors, searched stars and products.

- `selection.parquet`: candidates and the stars drawn, with position, Tmag, Teff, sectors and reason.
- `tic_params.parquet`: the stellar parameters of the drawn stars.
- `field_sectors.json`: the field outline and its sectors.
- `search_status.parquet`: the search state of every star.
- `files.parquet`: the light-curve files and products per star.
- `fetch_failed.parquet`: stars the fetch dropped, with the reason.
- `veto_intervals.parquet`, `fetch_log.parquet`, `runs.jsonl`, `LABEL.txt`.

## Per campaign report (`previews/campaign-<N>[@<commit>]/`)

These give the promoted TCEs, the triage funnel per rule, the survivors, the second look and the eclipsing-binary candidates.

- `promoted_tces.csv`, `first_look.json`, `novelty.csv`.
- `triage/`: every table and summary (`triage_tces.csv`, `triage.json`, `triage.md`, survivors' tables), first reports and re-triages.
- `second_look/`: `second_look.csv`, `second_look.json`, `second_look.md`.
- `eb_candidates/`: `eb_candidates.csv`, `eb_candidates.json`, `eb_candidates.md`, `known_binaries.csv`, the VSX cone and its provenance.

## Stars shown in figures (`campaigns/campaign-<N>/`)

These cover every triage survivor, every second-look event and its same-time neighbours, and every eclipsing-binary candidate. They give the light curves of the false-positive classes, the survivors and the binaries.

- `lightcurves/tic<TIC>_points.parquet` and `_segments.parquet`.
- `search/observed/tic<TIC>_*`: detections, events, TCEs, duo candidates, periodic search and summary.

## Vetting and follow-up

These give the vetted stars' light curves, fits, difference images, centroids, the follow-up of TIC 28245562 and its PRF panels.

- `previews/vetting@*/<TIC>/`: every table, the light-curve tables and `vetting.json`.
- `previews/followup@*/<TIC>/`: every table, the archive replies, the light-curve tables, `ctoi_draft.txt` and `followup.json`.
- `cache/tesscut/tic<TIC>_s*.fits`: the TESScut cubes of the vetted stars, about 47 MB a sector.

## Runs

These give the run times and the decisions made on TIKE.

- `campaigns/cotrend/retention/*_summary.json`: the basis decisions.
- `runs/p3_*.log`, `runs/p3_campaign_series.*`.

## Read after the review of 2026-12-19, on the development machine

The review's checks read files already here; nothing new came from TIKE.

- `previews/vetting@7bcf3e1/<TIC>/`: the vetting of every other survivor star, run on the development machine against the copy of the TIKE files (campaigns 4 to 20) and against the development machine's own data (campaign 2). The TESScut cubes it fetched are in `cache/tesscut/`.
- `campaigns/campaign-<N>/files.parquet`: which sectors of each star have a TESS-SPOC light curve (the rate limit).
- `campaigns/injection/lightcurves/tic<TIC>_points.parquet` and `tic_params.parquet`: the injection campaign's stars, to draw its single events again (the rate limit).
- `paper/cand_extra.json`, in the repository: the Gaia DR3 query and the PRF chi-squares of TIC 28245562 (`paper/scripts/cand_extra.py`).

No sealed gate file, lock, raw cache other than those cutouts, or basis travels. PNG files are left out: every figure is drawn again from the tables.
