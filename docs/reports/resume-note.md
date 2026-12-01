# Resume note (paused 2026-11-23T07:52Z, operator instruction)

Every golge chain and process was stopped. Nothing is running.

- **Completed work:** none lost. Jobs are recorded in the manifests, and each fit writes one file per job.
- **Repository:** `main` is clean at the commit holding this note.
- **Fitter work:** on branch `fit-budget`, committed and not merged (`1b29944`).
- **Data:** `%LOCALAPPDATA%\golge\Cache`, written `<data>` below (GOLGE_DATA_DIR unset).

## Where everything stopped

**Gate, fold 0: sealed. Attempt 1 is not to be resumed.**
- Path B was decided by the operator's rule at 06:46Z. The estimate is in `open-questions.md` (`a6dee77`).
- Attempt 1 was stopped at 06:50Z with 10 of 20 fit jobs done, counted from the manifest, together with its chain (`<data>/code/5dda91d/scripts/p3_gate_run_chain.sh`).
- Its outputs stay where they are and are never opened, listed, moved or reported: `campaigns/gate/gate_fold0_objects.parquet` and `campaigns/gate/fits/`. This is recorded in ADR 0001 (`07ff7f9`).
- **Do not restart `p3_gate_run_chain.sh`.** At any commit it would rerun `g10_evaluate` on fold 0.

**Gate, fold 1: not started.**
- Nothing has been prepared, fetched, based or searched.
- It waits for the fitter change to be finished and merged (below), and for the operator's choice of the fold 1 path (last section).

**Injection: stopped in `injection-run`, on frozen copy `8f7493d`.**
- Manifest `campaigns/injection/manifest.duckdb`:
  - injection-search: 292 done;
  - injection-recovery: 3,700 done of 11,704; 8,004 remain.
- The two jobs running at the stop belonged to TIC 35911383, each about 2.4 h, and had run about 2 h. They are not marked done and will rerun from the start.
- That star has about 44 jobs, roughly 53 h at 2 workers. Its open question (dated 2026-11-23T03:55Z in `open-questions.md`) is undecided; option 1, let it run, applies until you decide.
- **Lock left in place:** `campaigns/injection/run.lock` holds pid 23756, now dead, so the lock is stale. `scripts/p3_injection_now.sh` does not move stale locks itself, and the lock module never deletes them. Move it aside by hand before resuming; command below.
- **Partial files:** the two unfinished jobs may have left outputs in their own `out_dir`. Each job overwrites its outputs when it runs again.

**Fitter change (path B prerequisite, operator items 1–4): items 1 and 2 done, item 3 part done, item 4 not done.**
- **Diagnosis, item 1.** Done on development data, fold 0 inputs only; the summary is in `open-questions.md`.
  - The stall on TOI-700 e and TOI-2525 c is the uniform ellipsoid sampler on a thin P–T0 ridge (correlation −0.86 and −0.93) joined to a curved b–k–T14 grazing region.
  - Ablation on TOI-700 e:

    | Setting | Run time | Calls |
    |---|---|---|
    | old (stopped, not converged) | 27,293 s | 9.5e6 |
    | rslice only | 518 s | 5.4e5 |
    | reference epoch only | 1,346 s | 8.7e5 |
    | both | 494 s | 5.3e5 |

- **Change, item 2.** Branch `fit-budget`, commit `4e4762a`. It is a reference epoch for periodic mid-times plus `sample = "rslice"`, in `configs/validation.toml [fit]`. The likelihood is unchanged. Tests pass.
- **Development run, item 3a.** `dev_run.py` on the 20 fold 0 fit inputs: 11 of 20 done, all converged.
  - TOI-700 e: 379 s.
  - TOI-2525 c: 794 s, 1.25e6 calls.
  - The others: 43–259 s.
  - 9 remain. They resume from the per-job files.
- **Pilot injections, item 3b.** `scripts/p3_fit_validation.py`, frozen `4e4762a`, outputs in `campaigns/pilot/stages/fit_validation_4e4762a/`. Of 210 jobs (35 pilot stars × 3 injections × old/new):
  - new: 105 done (59 fitted, 46 "no data around the events");
  - old: 3 done;
  - no half-written file.
  - **Design flaw to fix before relying on the run:** 44 % of injections fall in data gaps ("no data"), because draw_grid places epochs anywhere in the span. They cost little but shrink n. The coverage comparison has not been computed.
- **Item 4 not done:** the merge with the budget rule and the ADR entry.
  - The `maxcall` rationale must be rewritten from the measured calls, which are not the copy fit's count. This departs from the letter of the rule and is to be stated in the ADR.
- **Inputs and logs kept** in `<data>/campaigns/gate/fit_dev/`:
  - `dev00–19.pkl` and `dev*_new.json`;
  - `fitprof/`: the copy fit's log, the probes and the ablation logs.
- **Tools** on the branch, in `scripts/wip_fit_dev/` (`.py.txt`, see its README).

**Open question: the T14 prior.** In `open-questions.md`, section "Fit priors: T14 at the prior's edge".

## Exact commands to resume

Run each from PowerShell, detached, with its parent outside the session. Verify 10 minutes after each launch.

**1. Injection (frozen `8f7493d`)** resumes injection-search, then injection-recovery. First move the stale lock aside (it only renames a file in the data directory):

```powershell
$inj = "$env:LOCALAPPDATA\golge\Cache\campaigns\injection"
Move-Item "$inj\run.lock" "$inj\stages\stale_locks\run.lock.stale-20261123T0750Z"
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'GOLGE_FROZEN=1 GOLGE_VENV=/c/Users/mehme/Desktop/golge/.venv bash /c/Users/mehme/AppData/Local/golge/Cache/code/8f7493d/scripts/p3_injection_now.sh'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

- This starts the frozen copy directly. Running `scripts/p3_injection_now.sh` from the repository would freeze the current HEAD instead of `8f7493d` (operator decision: injection completes on `8f7493d`).
- Log: `<data>/runs/p3_injection_now.log`. Count progress from the manifest.

**2. Fitter development run (frozen `4e4762a`).** Resumable; the 9 remaining fits take minutes each.

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/AppData/Local/golge/Cache/code/4e4762a && cp /c/Users/mehme/Desktop/golge/scripts/wip_fit_dev/dev_run.py.txt /c/Users/mehme/AppData/Local/golge/Cache/campaigns/gate/fit_dev/dev_run.py && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src /c/Users/mehme/Desktop/golge/.venv/Scripts/python.exe -u /c/Users/mehme/AppData/Local/golge/Cache/campaigns/gate/fit_dev/dev_run.py C:/Users/mehme/AppData/Local/golge/Cache/campaigns/gate/fit_dev/dev >> /c/Users/mehme/AppData/Local/golge/Cache/campaigns/gate/fit_dev/dev/dev_run.log 2>&1'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

**3. Pilot fitter validation (frozen `4e4762a`).** Resumable: it skips jobs whose JSON exists.
- Fix the gap flaw above first. That is a new commit and a new frozen copy, and the outputs then go to a new directory.
- Then, from that copy:

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"C:\Program Files\Git\bin\bash.exe`" -lc 'cd /c/Users/mehme/AppData/Local/golge/Cache/code/<commit> && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src /c/Users/mehme/Desktop/golge/.venv/Scripts/python.exe -u scripts/p3_fit_validation.py C:/Users/mehme/AppData/Local/golge/Cache/campaigns/pilot/stages/fit_validation_<commit> --workers 2 >> C:/Users/mehme/AppData/Local/golge/Cache/campaigns/pilot/stages/fit_validation_<commit>/run.log 2>&1'"; CurrentDirectory = "C:\Users\mehme\Desktop\golge" }
```

- To resume the unchanged run instead, use `4e4762a` for `<commit>`. The pilot job list queries MAST TIC parameters, which takes about 10 min.

**4. Gate fold 1.** Only after item 4 is merged and the operator has chosen the path below. There is no chain for it yet.
- The commands are `golge gate-prepare --fold 1`, `gate-fetch`, bases (normal path only), `gate-search`, `gate-evaluate --fold 1` and `gate-report --fold 1`.
- A fold 1 chain is to be written and committed first, from `p3_gate_run_chain.sh` with fold 1, and without the injection rounds.

## Open decision: the fold 1 path

**Normal path.** Fold 1 bases by the fold 0 rule, as the operator decided on 2026-11-23 (ADR 0001 amendment, `d4302e0`; `configs/validation.toml [bases]`):
- a QLP CCD-sector is cotrended if it already has a basis, or if at least 3 fold 1 stars fall on it, in which case `golge gate-bases` builds one;
- the list is frozen with its sha256 before the first fold 1 QLP search;
- the cost is the new bases. For fold 0 they were network-bound (MAST and AWS) and took days with the outages.

**Fast path.** No new bases:
- fold 1 QLP star-sectors on a CCD-sector that already has a basis (pilot bases adopted under ADR 0005, and the fold 0 and injection bases) are cotrended;
- every other one is searched uncotrended, flagged, with the uncotrended thresholds (`configs/search.toml [uncotrended]`), the pipeline's defined fallback;
- the list is frozen the same way before any fold 1 QLP search.
- It skips the bases' network time. The cost is that more of fold 1 is searched uncotrended:
  - the gate then tests the fallback configuration more heavily than fold 0 did;
  - uncotrended QLP singles are not promoted, so fewer QLP singles can be recovered.
- Choosing it changes the fold 0 rule for fold 1, so it is the operator's decision and goes into the ADR before fold 1 starts.

Either way the detection statistic is split by QLP cotrending category, as for fold 0.
