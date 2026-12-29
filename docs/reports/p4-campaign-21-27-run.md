# Campaigns 21 to 27: the run of 2026-12-29

**Label: exploratory, validation incomplete.** No detection here is called a planet. **The triage below is the stage-1 triage** (`scripts/p3_campaign_triage.py`), which the campaign chain runs by itself. It is not the stage-2 triage that judges these campaigns: that one follows [pre-registration 2](../preregistration-2.md) with `scripts/p4_campaign_triage.py` and has not been run yet.

## What ran

- **Where:** one Google Colab machine (8 cores, 50 GB), instead of the TIKE trial of the [campaign plan](p4-campaign-plan.md). The helper scripts are in [`scripts/colab_campaigns/`](../../scripts/colab_campaigns/README.md); they start the project's own scripts unchanged.
- **Code:** commit `df49066`, from the kit of that commit. The platform check (`scripts/p3_platform_equivalence.py`) passed first.
- **When:** 07:30Z to 13:46Z on 2026-12-29, 14,000 stars. Campaign 21 alone: fetch 16 min, bases 30 min, search 30 min, first look and triage 21 min.
- **Data:** on that machine and in Google Drive, saved every 10 minutes; none of it is on the development machine.
- **An interruption:** MAST's TIC catalogue service failed for every query from about 09:53Z to before 10:28Z. The bases of campaign 23 and the selection of campaign 24 stopped and were started again at 10:45Z. How the wait was avoided afterwards is in the [notes on MAST](../mast-bulk-access-notes.md), section 5.

## Two settings changed in the Colab copy

Both are in `configs/runtime.toml`, which describes how a run is operated and is not part of the search's configuration hash. The repository's values are unchanged.

| Setting | From | To | When | Carry-over rule ([ADR 0001](../decisions/0001-scope.md), amendment of 2026-12-28) |
|---|---|---|---|---|
| `[campaign.night_mode] workers` | 4 | 8 | from campaign 21's search on | allowed: a worker count the rule names |
| `[mast] tic_box_budget_s` | 900 | 1 | from 09:37Z on, for steps that started later | **not among the values the rule named** |

**The second one was not allowed when it was changed.** It is a wait that the rule's list had left out; the author extended the rule the same day ([ADR 0001](../decisions/0001-scope.md), second addition of 2026-12-29). It was in force for campaign 23's bases step and for campaigns 24 to 27 and had no effect there, because MAST answered at the first try; a test with the unchanged 900 s gave the same stars as the stored selections of campaigns 22 to 27.

## Counts

| Campaign | Stars tested | Eligible | Searched | Promoted signals | Left by the stage-1 triage |
|---|---|---|---|---|---|
| 21 | 6,052 | 3,875 | 2,000 | 18,135 | 3 on 2 stars |
| 22 | 4,715 | 3,659 | 2,000 | 9,048 | 1 on 1 star |
| 23 | not noted | not noted | 2,000 | 59,629 | 2 on 2 stars |
| 24 | not noted | not noted | 2,000 | 28,748 | 0 |
| 25 | not noted | not noted | 2,000 | 1,192 | 1 on 1 star |
| 26 | not noted | not noted | 2,000 | not noted | 5 on 4 stars |
| 27 | not noted | not noted | 2,000 | 1,406 | 1 on 1 star |
| **All** | | | **14,000** | | **13 on 11 stars** |

"Not noted": missing from the operator's summary of the run, from which this table is written; the campaigns' own files hold it. In campaign 21 no star's search failed.

## The stage-1 survivors

- **Not known objects: 13 signals on 11 stars.** They are given here only as a count, without names or times, until the vetting under pre-registration 2 is done. The author read their figures on 2026-12-29. On that reading most look instrumental (an edge after a data gap, scattered light, a pattern that returns with the orbit) or like stellar variability; none is vetted.
- **Known objects found again,** which stage 1 sets aside: TIC 147898114 (campaign 22, five single events), TIC 155877220 (campaign 23, one event) and TIC 341938350 (campaign 25, six events), all three community candidates on ExoFOP.

## What follows

The stage-2 triage of these seven campaigns, with every difference from this one listed, and then the vetting of its survivors. The scripts for both were written after the survivors above had been read ([note of 2026-12-29](../preregistrations.md)).
