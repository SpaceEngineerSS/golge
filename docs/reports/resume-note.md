# Resume note (paused 2026-12-06T08:33Z, operator instruction: the project is paused for an indefinite time)

**Nothing is running and nothing restarts on its own.** Every golge chain, watcher and process was stopped; the session's supervision timer was stopped; the queue is disabled in the configuration. Nothing was deleted and nothing was pushed.

- **Repository:** on `main`, clean at the commit holding this note. Not pushed. It must stay on `main`: the chains copy the repository's HEAD when they start, and the watchers start nothing on another branch.
- **Data:** `%LOCALAPPDATA%\golge\Cache`, written `<data>` below (GOLGE_DATA_DIR unset). Free disk on C: 58 GiB at the stop.
- **Label of every campaign output:** exploratory, validation incomplete. No detection is a planet or a candidate statement.
- **No scheduled task exists** for the project (the Windows task list was checked), and no chain is waiting: the only way anything starts is one of the commands below.

## Where everything stands

| Item | State |
|---|---|
| Campaign 1, (60, -30), 4 sectors, 2,000 stars | **Done.** 2,677 promoted TCEs, 55 for review, 0 survive the triage. Reports in `<data>/previews/campaign-1/` |
| Campaign 2, (120, +20), 5 sectors, 2,000 stars | **Done.** 7,506 promoted TCEs, 230 for review, 4 survive (3 stars), all read by hand: two eclipses of one eclipsing binary (TIC 386838610, 13.77 d), one likely eclipsing binary leaning to a blend (TIC 63015614, closer look in `<data>/previews/campaign-2/tic63015614/`), one common systematic of Sector 71 (TIC 408813027). None worth following |
| Campaign 3, (330, +75), 18 sectors, 2,000 stars | **Stopped in the bases step** (`c02_bases`), at a boundary between two CCD-sectors. Details below |
| Campaigns 4, 5, 6: (210, +75), (270, +45), (90, +75) | **Not started.** Fields configured (`configs/exploratory.toml [fields.campaign-N]`), nothing fetched. The chains of 4 and 5 ended on 2026-12-06 with "not started (after the start deadline)"; no chain of 6 was ever launched |
| Gate, fold 0 | **Sealed.** Attempt 1 is never resumed (rules in the older notes below) |
| Gate, fold 1 | **Failed** on the primary computation and on the clean subset (`docs/reports/p3-gate-fold1.md`); post-mortem written (`docs/reports/p3-gate-fold1-postmortem.md`). Fold 1 is development data now and is not evaluated again |
| Gate, fold 2 | **Untouched.** Never drawn on, searched or read |
| `gate-fixes` | **Not merged.** Branch `gate-fixes` at `0586d02`, worktree `..\golge-gatefixes`; b1 (period refinement) rejected on three development cases |
| Triage report columns (edge 0.45 d, bad flux share, same time across stars) | Done, report level only; calibration in `docs/reports/p3-triage-calibration.md` |
| Search, masks, thresholds | Unchanged since campaigns 1 and 2 ran |

### Campaign 3 in detail

- **Select:** done (`c00_select.done`). 6,009 TIC stars tested, 3,141 eligible, 2,000 selected; 33,565 files (28,981 QLP, 4,584 TESS-SPOC); sectors 17, 18, 19, 24, 25, 26, 52, 53, 57, 58, 59, 73, 77, 78, 79, 84, 85, 86.
- **Fetch:** done (`c01_fetch.done`). 2,000 stars, 0 incomplete; all 4,000 light-curve tables are in `<data>/campaigns/campaign-3/lightcurves/` (5.4 GiB). During the fetch the pipeline's 20 GB raw budget evicted 11,310 re-fetchable raw FITS (ADR 0006); the session deleted nothing.
- **Bases:** 15 of the 24 CCD-sectors of the addendum (`policy_campaign-3.json`, `61d40d405cf0`) are decided, each with 600 basis stars drawn; 9 remain. No step marker `c02_bases.done` exists, so a rerun resumes the step and builds only the 9.
  - **Basis built (6):** `s0024_c4_1`, `s0057_c3_3`, `s0058_c3_3`, `s0059_c3_4`, `s0073_c3_4`, `s0084_c3_3`.
  - **No basis, retention test failed (5):** `s0077_c4_1`, `s0078_c4_1`, `s0079_c4_2`, `s0085_c3_3`, `s0086_c3_4` (median depth loss above the 5 % limit at long durations in the four summaries read; the fifth was not read).
  - **No basis, retention not measurable (4):** `s0017_c3_3`, `s0018_c3_4`, `s0019_c3_4`, `s0025_c4_2` (no injection could be made; the cause was not examined).
  - **Remaining (9):** `s0018_c3_3`, `s0024_c3_4`, `s0025_c3_3`, `s0052_c3_3`, `s0052_c4_2`, `s0058_c3_4`, `s0077_c3_4`, `s0078_c4_2`, `s0079_c3_3`. About 9 to 13 min each.
  - The chain was stopped two seconds after the 15th decision was printed, before the 16th had written anything. The attempt's log is kept as `<data>/runs/p3_campaign3_chain/c02_bases.attempt.stopped_20261206T0832Z`.
- **Search:** not started. No star of campaign 3 has a valid search output; no first-look report and no triage exist for it (`<data>/previews/campaign-3/` does not exist).
- **Moved aside earlier that day, not deleted** (the first bases attempt got an empty answer from the TIC query, recorded 24 false "no basis" decisions and the search ran on them; supervision log, 2026-12-06T06:50Z): the 24 false summaries and plans in `<data>/campaigns/cotrend/gate_bases/stages/withdrawn_20261206_empty_tic_answer/`, the outputs of that search (398 stars) in `<data>/campaigns/campaign-3/stages/search_on_false_decisions_20261206/`; list in `<data>/runs/p3_campaign3_withdrawn_20261206.json`. They are not results and are not to be put back.
- **Lock left in the documented state:** `<data>/campaigns/cotrend/gate_bases/run.lock` holds the pid of the stopped process (14168), so it is stale. Leave it: the chain moves stale locks aside itself when it starts (`clear_stale`). No other `run.lock` exists under `<data>/campaigns`.
- **Logs:** `<data>/runs/p3_campaign3_chain.log` has no end line after its last "### CHAIN START" (a plain note records the stop); `<data>/runs/p3_campaign3_watch.log` likewise. The watcher had started nothing: `<data>/runs/p3_campaign3_chain/watch_launched` does not exist.

### The queue is disabled

`configs/exploratory.toml [queue] enabled = false`. While it is false, `scripts/p3_campaign_chain.sh N` runs no step for any campaign, begun or not: it ends at once with "### CHAIN DONE campaign-N not run (the queue is disabled ...)". The start deadline (`start_deadline_utc = 2026-12-06T06:00:00Z`) has passed as well, so campaigns 4 to 6 would not start even with the queue enabled.

## Exact commands to relaunch

Run each from PowerShell. Check first that the repository is on main and clean: `git -C C:\Users\mehme\Desktop\golge status -sb`.

**0. Enable the queue and commit.** The chains run from a frozen copy of HEAD (`<data>/code/<commit>`), so the change must be committed before any launch.

- In `configs/exploratory.toml [queue]`: set `enabled = true`.
- Only if campaigns 4 to 6 are wanted: set `start_deadline_utc` to the end of the new night (a campaign that has not begun does not start after it; campaign 3 has begun and is resumed whatever the hour).

```powershell
git -C C:\Users\mehme\Desktop\golge add configs/exploratory.toml
git -C C:\Users\mehme\Desktop\golge commit -m "Enable the campaign queue again"
```

The commit runs the pre-commit hook (ruff, mypy, pytest; 3 to 10 minutes). Never skip it.

**1. Campaign 3, the chain** (day mode: 2 workers, idle priority). It skips select and fetch, builds the 9 remaining bases (about 1.5 h), searches all 2,000 stars (3 to 5 h at 2 workers) and ends with "### CHAIN DONE campaign-3 searched".

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && bash scripts/p3_campaign_chain.sh 3'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

Night mode (4 workers when 8 GiB of memory are free), only on the operator's explicit instruction: the same command with `GOLGE_CHAIN_NIGHT=1 bash scripts/p3_campaign_chain.sh 3`.

**2. Campaign 3, the watcher.** Start it after the chain log shows the new "### CHAIN START CAMPAIGN-3" line (a few seconds). One instance only. When the chain ends with "searched" it writes the first-look report and the triage to `<data>\previews\campaign-3\` and ends with "### WATCH END first look exit 0, triage exit 0".

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && bash scripts/p3_campaign_watch.sh 3'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

**3. The queue (campaigns 4, 5, 6), only if wanted and only after step 0 set a new deadline.** One chain and one watcher per campaign, launched in this order, each after the chain before it has written its new "### CHAIN START" line (a chain waits for the last marker line of the campaign before it, and the old logs of campaigns 4 and 5 end with a "DONE ... not started" line). Each campaign starts only when the one before it finished or failed cleanly, before the deadline, and with at least 25 GiB free on the data disk.

```powershell
foreach ($n in 4, 5, 6) {
    Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && bash scripts/p3_campaign_chain.sh $n'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
    Start-Sleep -Seconds 60
    Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && bash scripts/p3_campaign_watch.sh $n'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
    Start-Sleep -Seconds 60
}
```

Each of these fields has 10 to 13 sectors and no basis: about a day per campaign.

**4. Verify 10 minutes after a launch.**

- `<data>\runs\p3_campaign3_chain.log`: a new "### CHAIN START", "skip c00_select", "skip c01_fetch", "start c02_bases: bases".
- `<data>\runs\p3_campaign3_chain\c02_bases.attempt`: the line "29 QLP CCD-sectors searched; addendum 61d40d405cf0 builds [...]; 9 pending", and **no** "Query returned no results". A first CCD-sector line ("1/9 ...") follows within about 15 minutes with `n_basis 600`.
- `<data>\runs\p3_campaign3_watch.log`: "### WATCH START" and "waiting".
- The Python process runs at idle priority.

If the TIC query comes back empty again, the chain withdraws that attempt's empty decisions itself and retries three times, 30 minutes apart (`scripts/p3_campaign_bases_check.py`).

**5. Owed by a session after campaign 3 is searched** (operator instruction of 2026-12-06, parts E and F): read the figures of every triage survivor (up to 20) and add honest readings to `<data>\previews\campaign-3\triage\triage.md`; a closer look only for a survivor that is unflagged, not V-shaped at first sight and has an implied companion radius below 2 Jupiter radii; then update `<data>\previews\sabah-ozeti.md`. The helper scripts of the readings are in `<data>\runs\session_scripts_20261206\`.

## Open decisions for the operator

1. **"No deletion" and the 20 GB raw budget together.** The pipeline's own budget rule evicted 11,310 re-fetchable raw FITS during campaign 3's fetch. If no eviction at all is wanted, the budget has to be raised (about 45 to 50 GiB of raw files for campaign 3).
2. **Campaigns 4 to 6.** Queueing them again needs a new `[queue] start_deadline_utc`.
3. **Rule 4 of the field rule ranks by the most sectors**, so every campaign takes about a day. Several campaigns a night need a cost term in the rule.
4. **Audit of the earlier "no basis" decisions** (the frozen policy and the fold 1 addendum) for empty plans, after an empty TIC answer produced 24 false ones for campaign 3. A read-only count of plan rows; not run because it was not asked for.
5. **`explore-bases` accepts an empty TIC answer as "no candidates".** A fix in the pipeline is proposed in `open-questions.md`, not implemented; the guard is in the chain script only.
6. **The move of the Gaia adapter to DR4** (`open-questions.md`): proposed, not implemented; the gate stays pre-registered on DR3. ARI no longer serves DR3; the ESA archive does.
7. **The same-time level** (2.4 times the expected count) separates the hand readings by a thin margin (2.09 against 2.74); it could be fixed on the injections.
8. **Nine of the 15 decided CCD-sectors of campaign 3 have no basis** (five failed the retention test, four were not measurable). Under the existing policy they are searched uncotrended. Whether that share is acceptable for comparing campaign 3 with campaigns 1 and 2, and why four sectors were not measurable, is open.
9. **Open from before:** `gate-fixes` is not merged (b1 rejected); the plan for fold 2; the period problem of the periodic fit; the orbit-boundary ramps that the 6 h edge trim of the masks does not remove.

## Storage: what would be reclaimable

From `docs/reports/storage-report.md`, measured read-only at 2026-12-06T00:59Z, **before campaign 3** (sizes in GiB; nothing deleted then or since by the session):

| Category | GiB |
|---|---|
| Raw FITS that meet the two manifest conditions (complete manifest entry, matching size), under `cache/mast` | 12.28 |
| Cotrending confirmation and diagnostic tables (`campaigns/cotrend/confirm`, `diagnostic`) | 0.31 |
| TIC tile cache (`cache/tic_tiles`) | 0.29 |
| Bulk indexes (`catalogs/bulk_index`) | 0.22 |
| Benchmark campaign (`campaigns/benchmark`) | 0.20 |
| Frozen code copies (`code/`) | 0.10 |
| Check copy of the pilot light curves (`campaigns/pilot/lightcurves_p3check`) | 0.09 |
| TESScut cutouts of the closer look (`previews/campaign-2/tic63015614/*.fits`) | 0.06 |
| **Total** | **13.57** |

**Not measured again after campaign 3 started.** Since then the raw cache has been held at the 20 GB budget by the pipeline, so the first row is larger now (up to about 20 GB of raw FITS; the share that meets the two conditions was not recounted), and campaign 3 added 5.4 GiB of light-curve tables, which are not reclaimable without a refetch of four hours. Free disk on C: went from 75.8 GiB to 58 GiB.

## Rules that stay in force

- Never open, list, move or report `campaigns/gate/gate_fold0_objects.parquet` or `campaigns/gate/fits/`; never restart `scripts/p3_gate_run_chain.sh`. Fold 2 stays untouched.
- Never open a live `manifest.duckdb`; copy the file first.
- Day mode is 2 workers; night mode only on the operator's explicit instruction.
- Deletions only under the operator's written safety rule (inside the data directory, raw FITS that meet the two manifest conditions, with a manifest of deletions); none was made in this session.

---

**Earlier notes, kept for their rules and commands only. Nothing in them is to be relaunched.**

# Resume note (2026-12-02T09:25Z: the fold 1 gate report is written; work stopped)

**Nothing is running and nothing is to be relaunched.** The fold 1 gate ran to its report: verdict **failed** on the primary computation and on the clean subset (`docs/reports/p3-gate-fold1.md`). Fold 1 is used under its state and is not evaluated again; the freeze stands; the first campaign is not planned. What follows is the operator's decision. The note below, of the pause of 2026-12-01, is kept for its commands and rules only.

---

# Resume note (paused 2026-12-01T14:56Z, operator instruction: the machine is shut down)

Every golge chain and process was stopped. Nothing is running.

- **Completed work:** none lost. Each decided CCD-sector is recorded by `gate-bases`, and the chain skips what is done.
- **Repository:** on `main`, clean at the commit holding this note. Not pushed.
- **Data:** `%LOCALAPPDATA%\golge\Cache`, written `<data>` below (GOLGE_DATA_DIR unset).
- **The repository must stay on `main`.** The fold 1 chain copies the repository's HEAD when it starts, and the watcher starts nothing if the repository is on another branch.

## Where everything stopped

**The freeze is in force** (ADR 0001, "final pre-gate decisions and the freeze"). The pipeline and the gate are not changed before the fold 1 gate report. Anything found is recorded as a known limitation. The work ends at the report, whatever the verdict.

**Fitter: merged as it is.**
- `fit-budget` is merged into main (`5a9be0f`).
- The pilot validation of the final fitter is recorded as not accepted on 1 of 12 tests: T14 at |z| < 1 is over-covered (0.839 against 0.683), the errors too wide, the conservative side. All 87 fits converged (ADR 0001, "validation of the final fitter").
- The gate report carries the label "fitter not accepted by the pilot validation (T14 over-covered at |z| < 1)". No further fitter change.

**Gate, fold 0: sealed. Attempt 1 is not to be resumed.**
- Never open, list, move or report `campaigns/gate/gate_fold0_objects.parquet` or `campaigns/gate/fits/`.
- **Do not restart `scripts/p3_gate_run_chain.sh`.**

**Gate, fold 1 chain (`scripts/p3_gate_fold1_run.sh`): stopped at 14:56Z in its first step, `b01_gate_bases`.**
- It ran from the frozen copy of `d68ef31` with `GOLGE_SEARCH_ONLY=1`, since 10:10Z.
- **Bases:** 10 of the 17 CCD-sectors of the frozen build list are decided (3 before 10:10Z, 7 after: `s0049_c4_3`, `s0050_c4_3` and `s0054_c3_1` without a basis; `s0093_c4_4`, `s0095_c4_4`, `s0096_c3_4` and `s0097_c4_1` with one). 7 remain, about 30–55 min each. The one in progress at the stop starts again.
- **No fold 1 star has been searched.** Nothing is evaluated; no fold 1 sealed output exists.
- No step marker exists yet in `<data>/runs/p3_gate_fold1_run/` (only `b01_gate_bases.log` and `preflight.log`).
- **Lock left in place:** `<data>/campaigns/cotrend/gate_bases/run.lock` holds the pid of the stopped process, so it is stale. Leave it: the chain moves stale locks aside itself when it starts (`clear_stale`).

**Watcher (`scripts/p3_gate_fold1_watch.sh`): stopped at 14:56Z while waiting.**
- It had started nothing: `<data>/runs/p3_gate_fold1_run/watch_launched` does not exist.
- Log: `<data>/runs/p3_gate_fold1_watch.log`.

**Everything else is finished:** the injection run, the duo correction with its recalibrated thresholds, the validation rerun.

## Exact commands to resume

Run each from PowerShell, detached. Check first that the repository is on main: `git -C C:\Users\mehme\Desktop\golge branch --show-current`.

**1. The fold 1 chain, search only.** It resumes the bases, checks them against the frozen list, then searches every fold 1 star (2 workers, idle priority), and ends with "### CHAIN DONE fold 1 searched; evaluation not started (search only)".

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && GOLGE_SEARCH_ONLY=1 scripts/p3_gate_fold1_run.sh'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

- Log: `<data>/runs/p3_gate_fold1_run.log`; each step's output in `<data>/runs/p3_gate_fold1_run/`.
- It runs from a frozen copy of main's HEAD. Since `d68ef31` only documents and the watcher script changed, so the search configuration is the same.

**2. The watcher.** Start it after the chain. It waits for the chain's "CHAIN DONE fold 1 searched" line, then starts the chain once from main without `GOLGE_SEARCH_ONLY` (the sealed evaluation, then `gate-report --fold 1`) and writes the label as `<data>/campaigns/gate/gate_fold1_report_label.txt`. It starts nothing if the chain fails.

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/Desktop/golge && bash scripts/p3_gate_fold1_watch.sh'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

- Log: `<data>/runs/p3_gate_fold1_watch.log`. It ends with "### WATCH END chain exit 0" when the report is written.
- Start one watcher only. It reads the last "### CHAIN" line of the chain's log, so start it after the chain has written its new "### CHAIN START" line (a few seconds after command 1).

**3. Verify 10 minutes after the launch:** the chain log shows "start b01_gate_bases" after a new "### CHAIN START"; the watcher log shows "WATCH START" and "waiting".

**4. When the watcher log ends with "WATCH END chain exit 0":** write the fold 1 gate report from `<data>/campaigns/gate/gate_fold1_report.json`: the verdict, every statistic overall and split by no QLP, QLP cotrended, QLP uncotrended and mixed, the non-converged counts, and the label. Then stop.

## Rules while it runs

- Never open a live `manifest.duckdb`; copy the file first.
- No gate statistic or fit result is read before the report. `gate-report --fold 1` is the only reader of the sealed directory.
- Day mode is 2 workers; night mode (4) only on the operator's explicit instruction.
