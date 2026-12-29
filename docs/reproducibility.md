# Reproducing the survey

Every stage is one command. Each writes into the data directory (`GOLGE_DATA_DIR`, or the platform user cache directory when it is unset), records the configuration hash it ran under, and can be rerun after a stop: finished steps are skipped. Outputs are labelled "exploratory, validation incomplete".

## Environment

The environment is locked in `uv.lock` (Python 3.12). TRICERATOPS has its own locked environment in `envs/triceratops/`.

```bash
uv sync --frozen
uv run golge info
```

On Linux, including TIKE: `bash scripts/linux_install.sh`, which runs `uv sync --frozen --python 3.12 --python-preference only-managed`.

## Data

Nothing has to be downloaded by hand. Each stage fetches what it needs from public archives that need no account or key: light curves from MAST and its public AWS bucket, the TIC and TESScut from MAST, Gaia from ESA, catalogues from VizieR and SIMBAD, known objects from ExoFOP and the NASA Exoplanet Archive. Every URL is in `configs/endpoints.toml`, taken from the service's own documentation. A campaign of 2,000 stars keeps 2 to 3 GiB of tables; the raw-file cache is capped at 20 GB and refetches what it evicts (ADR 0006).

## Stages

| Stage | Command | Writes |
|---|---|---|
| Known objects (TOIs, CTOIs, Exoplanet Archive, TESS EBs) | `uv run golge sync-known` | `<data>/known/` |
| One campaign: select, fetch, cotrending bases, search, first look, triage | `GOLGE_QUEUE_ENABLED=1 bash scripts/p3_campaign_continue.sh <N>` | `<data>/campaigns/campaign-<N>/`, `<data>/previews/campaign-<N>/` |
| A series of campaigns, one after another, each followed by its second look and eclipsing-binary report | `bash scripts/p3_campaign_series.sh <N>-<M>` | as above, per campaign |
| Re-triage a finished campaign with the current rules | `bash scripts/p3_campaign_retriage.sh <N>` | `<data>/previews/campaign-<N>@<commit>/triage/` |
| Second look | `bash scripts/p3_second_look.sh <N>` | `<data>/previews/campaign-<N>@<commit>/second_look/` |
| Eclipsing-binary candidates | `bash scripts/p3_eb_candidates.sh <N>` | `<data>/previews/campaign-<N>@<commit>/eb_candidates/` |
| Triage recovery (injection and recovery; synthetic) | `bash scripts/p3_triage_recovery.sh plan run measure report` | `<data>/triage_recovery/` |
| Validation gate, for the record only: every fold is used or sealed, so no step of it is run again ([how fold 2 ran](reports/p4-gate-v2-proposal.md)) | fold 2: `scripts/p4_gate_v2_fold2.py`, `scripts/colab_fold2_exam/exam.sh` | `<data>/campaigns/gate/` |
| Vetting of survivors, campaigns 1 to 20 | `bash scripts/p3_vetting.sh <TIC> [<TIC>...]` | `<data>/previews/vetting@<commit>/<TIC>/` |
| Stage-2 triage, campaigns from 21 on ([pre-registration 2](preregistration-2.md)) | `bash scripts/p4_campaign_triage.sh <N> [<N>...]`, after the campaign's own first look and stage-1 triage | `<data>/previews/campaign-<N>/triage2/` |
| Stage-2 vetting of survivors | `bash scripts/p4_vetting.sh <TIC> [<TIC>...]` | `<data>/previews/vetting2@<commit>/<TIC>/`, with the catalogue snapshot in `runs/` beside it |
| Follow-up of one single event | `bash scripts/p3_followup.sh <TIC>` | `<data>/previews/followup@<commit>/<TIC>/` |
| The paper | `make -C paper` | `paper/build/` |

The queue in `configs/exploratory.toml` is disabled (`[queue] enabled = false`), so a campaign starts only with `GOLGE_QUEUE_ENABLED=1`, the operator's explicit start.

## Run times

Measured, not promised: a campaign of 2,000 stars took 2 to 6 hours on TIKE's 4-core server (supervision log, 2026-12-17 and 2026-12-18); the vetting takes minutes to half an hour per star and the follow-up 30 to 40 minutes. The development machine and TIKE give the same search outputs ([platform equivalence](reports/p3-platform-equivalence.md)).

## What a rerun cannot reproduce exactly

The archives change: a later QLP or TESS-SPOC release, new sectors, or an updated catalogue gives a different input. Each table records the product version and retrieval date of what it read, and the paper's numbers come from the files the runs wrote.
