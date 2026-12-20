# The survey paper

`golge.tex` is the survey paper (AASTeX v7.0.2, two columns); `rnaas.tex` is the research note on TIC 28245562. Both print every number through macros that `scripts/numbers_table.py` writes from the pipeline's own files: `numbers.tex`, `tab_campaigns.tex`, `tab_prereg.tex` and `tab_survivors.tex`. `numbers.csv` gives each value, the text the paper prints and the file and key it came from. Nothing in the text is typed by hand; the readings of the survivors in `tab_survivors.tex` are words, kept in `readings.csv` with the report each was taken from (the three vetted stars print their vetting verdict).

Two kinds of input are not the pipeline's own output. The checks added after the reviews query archives and are run by hand; their outputs are committed and read by `numbers_table.py`: `cand_extra.json`, `inconclusive_extra.json`, `gap_extra.json`, `dr4_extra.json` (with `dr4_epoch_rv_299142174359616256.csv`, the Gaia DR4 epoch velocities it fits), `injection_depth.json` (it reads the injection searches' TCE files) and `occultation.json` (it reads `dr4_extra.json`, the epoch velocities, the follow-up of TIC 28245562 and `tess-response-function-v2.0.csv`, the TESS response function, version 2.0, from HEASARC). And `gate_postmortem.toml` transcribes the counts of the gate's post-mortem report, which `numbers_table.py` checks against the gate report's totals.

## Build

```bash
make pdf        # both PDFs from the committed numbers and figures; no data needed
make            # numbers, every figure and both PDFs, from the data
```

Pinned tools: tectonic 0.17.0 (`TECTONIC=` points at it) and AASTeX v7.0.2, which `make` fetches from the AAS and checks against its sha256. The bibliography style is a copy of AASTeX's `aasjournalv7.1.bst` with one fix, written by `make` to `build/bst/aasjournalv7.1-golge.bst` from `bst-reset.bst`: the original gives the first entry its reverse pass visits a lone "a" suffix (2010a with no 2010b). A journal submission uses the journal's own style. Python runs in the project's environment (`uv sync --frozen` at the repository root).

`make` (with data) reads two places:

- the local data directory (`GOLGE_DATA_DIR`, or the platform default): campaigns 1 to 3, the injection campaign, the triage recovery and the gate;
- the archive brought back from TIKE (`scripts/tike_pack_paper.sh`, list in `TIKE-FILES.md`), unpacked at `GOLGE_PAPER_TIKE`, by default `golge-paper-data` beside the repository.

A campaign's report is read from the newest tagged preview directory that holds it (`scripts/paperlib.py`). The vetting run is `vetting@ef08fcd`, the follow-up run `followup@28e6156` (a re-run of `followup@c2f18e5` with the same results that also saves the arrays behind its figures).

## Files

- `scripts/paperlib.py`: paths, sources and the figure style (Okabe-Ito colours, a marker or line style per series).
- `scripts/numbers_table.py`, `scripts/rate_limit.py`: the numbers table and the upper limit of section 8; its assumptions are in `limit.toml`.
- `scripts/fig_*.py`: one script per figure, each writing a vector PDF under `figures/`.
- `release.toml`: the repository URL and the DOIs the availability section prints; empty DOIs print a placeholder.
- `ack_archives.tex`: the archives' acknowledgements, verbatim from the pages `NOTICE` names.
- `refs.bib`: every entry fetched by its DOI from Crossref, with the collaborations written as corporate authors; `GumusSurvey` is a placeholder for the survey paper until it has a DOI.
- `readings.csv`: the reading of every triage survivor that was not vetted, with its source report.

The label of everything here: exploratory, validation incomplete. No object is called a planet.
