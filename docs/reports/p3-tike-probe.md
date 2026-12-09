# Moving the campaign runs to TIKE: the probe kit, what is Windows-specific, what must travel (2026-12-09)

Operator instruction of 2026-12-09: the campaign runs move off the development machine to TIKE (STScI's JupyterHub, Linux, beside the MAST data on AWS). This note covers the preparation only. **Nothing was changed in the chain, the pipeline or the configuration; nothing long was run; the project stays paused and the queue stays disabled.** Nothing is made public: the archive is uploaded by the operator to their own TIKE home directory.

What is known about TIKE from its own pages (read 2026-12-09; not measured): it is at `https://timeseries.science.stsci.edu`, free, entered with a MyST account, "comparable to a modern laptop" with four cores, and the home directory persists between sessions. **Not found on its pages: the storage limit, the memory, and when an idle server is stopped.** The probe measures the first two and tests the third. Whether day-long batch jobs are an accepted use of a free shared service is not stated on the pages read; it is a question for the operator to put to STScI before a campaign runs there.

## 1. The probe kit

- **Archive:** `git archive` of main (no data, no `.git`), written to `<data>/tike-kit/` with the instruction file `TIKE-TALIMAT.md` (Turkish). The archive holds the probe: `scripts/tike_probe.sh`, `scripts/tike_probe_fetch.py`, `scripts/tike_probe_files.csv`.
- **One command** in the TIKE terminal unpacks the archive and runs the probe; one more, at least 40 minutes later, appends the result of the heartbeat test. Everything the probe writes is under `~/golge-probe/`; the report is `~/golge-probe/tike-probe-report.txt`.
- **What the report holds:**
  1. Machine: kernel, CPUs visible and the container's CPU limit, memory and the container's memory limit, free disk of home and `/tmp`, quota if a quota command exists, write speed (256 MiB), Python version, which tools exist (uv, pip, conda, git, tmux, screen, setsid, nice, ionice, crontab, systemctl, a C compiler).
  2. Outbound network: one listing request to the AWS open-data bucket and one request to the MAST API page (both URLs read from `configs/endpoints.toml`), and one small package downloaded by pip from its configured index.
  3. Environment: `uv sync --frozen` (the locked versions of `uv.lock`, Python 3.12; uv is installed with pip if the image lacks it), its time, every line of the install log that names an error or a build from source, then an import of each dependency, so a package that fails on that Linux image is named. If uv cannot be used the probe falls back to `pip install -e` and says in the report that the versions are **not** the locked ones.
  4. The offline unit tests (the default selection: no network, no integration), with the time.
  5. The fast fetch: the campaign's own indexed fetch (`fetch_indexed`, 8 connections) for the first 20 selected stars of campaign 3 (349 files: 291 QLP, 58 TESS-SPOC, Sectors 17 to 86), with the timings beside this machine's.
  6. A detached job (`nohup` and `setsid`) that writes a line every 30 s for 30 minutes. The operator closes the browser tab; the later `check` reports how many lines were written, the largest gap between lines, whether the job reached its end and whether the server was restarted.
- **This machine's fetch numbers, for the comparison** (16 threads, 15.3 GiB, a home connection): the same 20 stars took 114.9 s of download and 12.4 s of normalising inside the first batch of 100 stars of campaign 3 (`fetch_log.parquet`, 2026-12-06; the log gives one download figure per batch, shared equally among its stars). The whole campaign-3 fetch took 4.0 h for 2,000 stars and 33,565 files.
- **Tested here:** the scripts' syntax, the reader of `endpoints.toml`, and the fetch script on two of the twenty stars into a scratch data directory (32 files, all from the AWS bucket, 14.8 s). The probe as a whole was not run: it needs Linux.

## 2. What in the campaign chain is Windows-specific

Nothing below was changed. "Chain" is `scripts/p3_campaign_chain.sh`, "watcher" is `scripts/p3_campaign_watch.sh`.

| # | Where | What it does now (Windows, Git Bash) | Linux equivalent |
|---|---|---|---|
| 1 | The launch (resume note, journal) | `Invoke-CimMethod Win32_Process Create` starts Git Bash outside the session, so the chain outlives the terminal | `nohup setsid bash scripts/p3_campaign_chain.sh N > /dev/null 2>&1 < /dev/null &`; `tmux` or `systemd-run --user` if the image has them (the probe lists them). **Whether any of these outlives the JupyterHub server is what the heartbeat test answers** |
| 2 | Chain l. 42, 57; watcher l. 30, 42 | Data directory when `GOLGE_DATA_DIR` is unset: `$(cygpath -u "$LOCALAPPDATA")/golge/Cache` | The Python side already resolves it by platform (`platformdirs`: `~/.cache/golge`). The shell must take the same directory: either require `GOLGE_DATA_DIR`, or ask Python (`python -c "from golge.paths import data_dir; print(data_dir())"`) |
| 3 | Chain l. 84, 147, 180 (`cygpath -m`, `win()`) | Turns a Git Bash path into a Windows path for Python | Not needed: the path is passed as it is |
| 4 | Chain l. 55; watcher l. 40 | `powershell.exe ... PriorityClass = 'Idle'` on the shell's Windows pid (`/proc/$$/winpid`) | `renice -n 19 -p $$` and `ionice -c 3 -p $$` (the probe tests both are allowed). The Python workers already lower themselves on any platform (`golge.process.background`: nice 19 and the idle I/O class outside Windows) |
| 5 | Chain l. 143, 146; watcher l. 110, 119 | Interpreter `<venv>/Scripts/python.exe` | `<venv>/bin/python` |
| 6 | Watcher l. 56 | Logs the Windows pid from `/proc/$$/winpid` | `$$` |
| 7 | `golge.mast_limit` | File lock by `msvcrt.locking` | Already has the other branch (`fcntl.flock`). To check there: `flock` on the home file system if it is a network file system |
| 8 | `pyproject.toml` | `windows-curses` (only on Windows, by its marker) | Nothing: Linux has curses |
| 9 | Session helpers (`stop_tree.ps1`, the PowerShell process lists of the supervision) | Stop a chain's process tree, list processes and priorities | `pkill -f`, or `kill` on the chain's process group; `ps -o pid,ni,cmd` |

**Not Windows-specific, but they will not work unchanged on a JupyterHub:**

| # | Where | Why | What it would need |
|---|---|---|---|
| A | Frozen code copy (chain l. 38-51; watcher l. 27-39) | `git archive HEAD` of the repository: the uploaded archive has no `.git` | Either a git repository on TIKE (an upload of a bundle, or `git init` and one commit of the unpacked archive), or the copy made from the unpacked archive and named by the commit in the archive's name |
| B | Watcher l. 86-92 | Starts nothing unless `git branch --show-current` is `main` | The same repository as in A, or the test dropped there |
| C | `golge.campaign.lock.lock_state` | A lock is "stale" only when its host name equals this host's and its pid is dead; otherwise it is "foreign" and nothing moves it. **A JupyterHub server usually gets a new host name at every start**, so a lock left by a stopped server would block the next run for ever | A rule for foreign locks on a single-user service (for example: foreign and older than the server's start is stale); to be decided, not assumed |
| D | `golge.campaign.runner` (free memory, night mode) | `psutil.virtual_memory()` reports the node's memory in a container, not the container's limit | Read the cgroup limit (`/sys/fs/cgroup/memory.max`), which the probe reports beside `free -h` |
| E | `configs/runtime.toml` | Workers and thresholds are written for this machine (2 by day, 4 in night mode at 8 GiB free, "16 threads here") | New values from the probe's CPU and memory numbers, with their rationale |
| F | `[disk] raw_budget_gb = 20` and `[queue] min_free_disk_gb = 25` | Sized for a 953 GiB disk | New values from the probe's free disk and quota |
| G | Supervision | A session on this machine checks the logs every 30 minutes | The logs are on TIKE; someone has to download them or look there |

## 3. What would have to travel with the code for a real campaign

Sizes measured read-only on 2026-12-09 (file-system sizes; GiB = 2^30 bytes). The sealed gate files (`campaigns/gate/fits/`, `gate_fold0_objects.parquet`) were not listed and do not travel.

**Needed, because a decision or an exclusion depends on it:**

| What | Path under `<data>` | Size | Why |
|---|---|---|---|
| Adopted bases | `campaigns/cotrend/bases/` | 80.9 MiB (230 files) | The search cotrends with them; rebuilding one costs about 10 min and must give the same decision |
| Basis decisions and addenda | `campaigns/cotrend/gate_bases/` (policy files, `retention/`, the two header lookups) | 32.7 MiB (2,346 files) | A decided CCD-sector is never rebuilt; without the records the same sectors would be decided again |
| Earlier decisions | `campaigns/cotrend/adopt/` | 19.1 MiB (185 files) | Read as decided beside `gate_bases` |
| Held-out star lists | `campaigns/gate/pool.parquet`, `campaigns/gate/selection.parquet`, `campaigns/injection/selection.parquet`, `campaigns/pilot/selection.parquet`, `campaigns/benchmark/selection.parquet` | 0.3 MiB together | No basis and no campaign may draw these stars. They are lists of stars, not sealed results; all the same they are validation inputs, so **whether they may leave this machine is the operator's decision** |
| Selections of campaigns 1 and 2 | `campaigns/campaign-1/selection.parquet`, `campaigns/campaign-2/selection.parquet` | 0.5 MiB | The no-overlap rule of the fields |
| Known-object tables | `known/` | 16.9 MiB (15 files) | The novelty tags of the reports; can be fetched again, but then with a later date |
| **Total needed** | | **about 150 MiB** | |

**Saves hours, can be rebuilt there:**

| What | Path | Size | Cost of rebuilding |
|---|---|---|---|
| Bulk indexes | `catalogs/bulk_index/` | 424.8 MiB (142 files) | About 2.5 min a sector on this machine; 17 QLP and 18 TESS-SPOC sectors took 30 min for campaign 3 |
| TESS target lists, limb-darkening tables | rest of `catalogs/` | 9.8 MiB | Minutes |
| TIC tile cache | `cache/tic_tiles/` | 301.0 MiB (552 files) | Hours of MAST queries (used by the validation selections, not by the campaign field query) |

**Campaign 3, if it is finished there instead of started again:**

| What | Path | Size | Note |
|---|---|---|---|
| Light-curve tables | `campaigns/campaign-3/lightcurves/` | 5.33 GiB (4,000 files) | The 4.0 h fetch; on TIKE the fetch may be fast enough to repeat instead (the probe's number decides) |
| Selection, file list, stellar parameters, field sectors, label, run records | the other files of `campaigns/campaign-3/` | about 1.3 MiB | Needed in any case: the draw is frozen in them |
| Set aside on 2026-12-06 | `campaigns/campaign-3/stages/` | 33.0 MiB | Not results; does not travel |

**Does not travel:** the raw cache (`cache/mast`, held at the 20 GB budget, re-fetched from AWS), the frozen code copies (`code/`, 117 MiB), the run logs (`runs/`, 11.7 MiB), the previews (91.6 MiB; reports for reading here), the search outputs of campaigns 1 and 2 (213.6 MiB; needed only to regenerate their triage), the gate, the injection and the pilot campaigns.

So a campaign on TIKE needs the code archive (tens of MiB) and about 150 MiB of decisions and lists; with the indexes about 0.6 GiB; with campaign 3's tables about 6 GiB.

## 4. Points for the operator

1. **Is a day-long detached job allowed on TIKE, and does it survive?** The heartbeat test answers the second half only. If the server is stopped when the browser closes, a campaign there would need another way to run (a notebook kept open is not a detached chain).
2. **The held-out star lists** must travel for the exclusions to hold; they are validation inputs. Decide before anything is uploaded.
3. **Reproducibility of the comparison.** Campaigns 1 and 2 ran on Windows. Before a campaign on Linux is compared with them, the equivalence of the search on the two platforms should be shown on a few stars under the existing equivalence criteria (times in units of their uncertainty); the unit tests alone do not show it.
4. **Locks on a service whose host name changes** (row C): a rule is needed before the first chain runs there.
5. **The archive carries the author's name and e-mail address** (`pyproject.toml`, `CITATION.cff`) into the TIKE home directory. It is not published by that; stated so that it is not a surprise.
