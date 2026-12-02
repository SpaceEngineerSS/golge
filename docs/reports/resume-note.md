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
