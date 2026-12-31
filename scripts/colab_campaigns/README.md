# Campaigns 21 to 27 on Google Colab

What ran on 2026-12-29 ([report](../../docs/reports/p4-campaign-21-27-run.md)), written with the help of an AI assistant and kept as it ran, with two changes: `camp.sh` is the version of the same evening, whose saves take a lock (two saves at once had spoiled an archive), and `masttest.py` asks for another star by identifier. These files only start, watch and save. The campaigns themselves are the project's own scripts, unchanged, from the kit of `scripts/make_kit.sh`.

| File | What it does |
|---|---|
| `camp.sh` | `setup` checks the kit's two archives by sha256 and its commit, unpacks them and installs (`scripts/linux_install.sh`). `equiv` runs the platform check (`scripts/p3_platform_equivalence.sh`). `run N...` starts `scripts/p3_campaign_series.sh`. `saver` copies what changed to Google Drive every 10 minutes, as one archive; `restore` unpacks those archives; `status` shows progress. |
| `sup.sh` | Runs campaigns one behind the other: the next starts when the light curves of the one before are fetched. The bases step takes one campaign at a time, so a campaign that stops there is started again; finished steps are skipped. |
| `idx.py`, `idx2.py` | Build the per-sector file indexes ahead of a campaign, several at once, with the project's own functions and shorter waits, in a folder of their own; a table is moved into place only when it is whole. `idx.py` reads the sectors of a drawn field; `idx2.py` asks TESScut for those of a field that is not drawn yet (pointings only). |
| `tiles.py` | Fetches the small TIC cones of coming fields ahead (`tiles.py K OF`: part K of OF). Part 0 first compares three cones with stored ones, byte by byte. |
| `rest_up.sh` | Campaigns 65 to 108 (added 2026-12-31): fetches the commit that defines them, checks the carry-over rule, puts `scripts/p4_rest_select.py` in the place of the target draw and starts the campaigns and their triage. It edits copies of the later versions of `camp.sh` and `sup.sh` that ran campaigns 28 to 64 on that machine. |
| `corrections.sh` | The identity test of ADR 0001, addition of 2026-12-31: the development stars searched before and after the two corrections. |
| `left_up.sh` | The stars left (campaigns 37 and 81, one star of 100), started only when that test has passed. |
| `masttest.py` | Times five kinds of TIC query, to see which of them MAST answers. |
| `planets.sh` | The planet recovery of campaigns 21 to 108 ([rule](../../docs/reports/p4-planet-recovery.md)): `planets.sh <commit>`. Goes on where it stopped. |
| `repeating.sh` | The stars that only the repeating rule removed ([rule](../../docs/reports/p4-repeating-stars.md)): `repeating.sh <commit>`. Goes on where it stopped. |
| `ticcheck.py` | Tests whether `[mast] tic_box_budget_s` changes a campaign's stars (`ticcheck.py N...`): with the unchanged 900 s, a field's TIC rows against those from the small cones and against the stored selection. The comparison with the cones says something only when the box query was answered; the log warns when it was not. Result: [ADR 0001](../../docs/decisions/0001-scope.md), second addition of 2026-12-29. |

**Run times** (8 cores, 50 GB): campaign 21 took 16 min to fetch, 30 min for the bases, 30 min to search and 21 min for the first look and the triage. Seven campaigns took 6 h 16 min in all, overlapping.

**Before using them for other campaigns:** `camp.sh` names the kit's folder, its two sha256 values and its commit (`df49066`), and `tiles.py` the fields of campaigns 22 to 27. All of them must be changed. The machine must pass `camp.sh equiv` first.
