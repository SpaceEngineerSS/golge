# The Linux port of the campaign runs (branch `linux-port`, 2026-12-09)

Operator instruction of 2026-12-09, after the TIKE probe (Medium server: 4 vCPU, 15 GiB, Ubuntu 24.04, home on NFS). Everything here is on the branch `linux-port` (worktree `..\golge-linux`), not merged; main is unchanged. **Nothing long was run on the development machine, nothing was run on TIKE, no campaign was started, the project stays paused and the queue stays disabled in the configuration.** The search, its masks and its thresholds are not changed: the changes are in how a run is launched, locked, planned and resumed, and in how step outputs are written to disk.

**Not tested on Linux.** There is no Linux host here. The Linux branches of the shell layer (`nohup setsid`, `renice`, `ionice`, `pgrep`, the frozen copy from an unpacked archive) were written from the probe's findings and are exercised for the first time by the install and the equivalence check on TIKE. The Windows branches, the Python changes and all tests were run here.

## 1. The two test failures on TIKE

| Test | What happened | Kind | What was done |
|---|---|---|---|
| `test_runner.py::test_background_lowers_and_reports_this_process` (`psutil.AccessDenied`) | The test lowered its own priority to nice 10 and then tried to put it back to 0. Outside Windows a process without privileges may make itself nicer but not less nice, so the restore was refused. The priority call of the pipeline itself had worked. | A test that assumed Windows, and a latent bug beside it: `background` would have raised the same error in a process that is already nicer than the configuration asks (a chain reniced to 19, configuration "below_normal" = 10) | The test now runs in a child process and restores nothing. `golge.process.lower_priority` leaves a process alone that is already at or below the wanted priority, and a refusal for any other reason is logged and not fatal. Two tests on synthetic processes |
| `test_validation.py::test_export_refuses_without_a_passing_gate_record` (`assert 1 == 3`) | `export-candidates` computes the git tree hash of `src/` and `configs/` before it reads the gate record. In code unpacked from an archive there is no `.git`: git failed, the command ended with a traceback and exit 1 instead of its refusal (exit 3). **Nothing was exported in either case**: the command stopped before the check, not after it. | A portability bug in the refusal path; the lock itself was not weakened | `gate.tree_hash` turns a git failure into a `GateError` ("not a git checkout"), which the command reports as "refusing to export", exit 3. So without a checkout the export always refuses: the state the record must match cannot be established. Tests: the error on an unpacked tree, and the refusal through the command |

The export lock is as strict as before on a checkout and stricter than a crash elsewhere: there is no path on which an archive copy exports.

## 2. Chain and watcher, platform-neutral

- **`scripts/lib_platform.sh`** (new, sourced): the data directory (`GOLGE_DATA_DIR`; on Windows, when unset, the platform cache directory as before; elsewhere it must be set), the interpreter of the environment (`Scripts/python.exe` or `bin/python`), paths for Python (`cygpath` only on Windows), idle priority (the Windows priority class, or `renice 19` and `ionice` idle), the frozen code copy, the detached launch (WMI on Windows; `nohup setsid` elsewhere) and the process list. A machine's settings come from an environment file (`~/.config/golge/env`), which does not exist on the development machine.
- **`scripts/lib_chain.sh`** (new, sourced): the step runner taken out of the chain unchanged in behaviour (log lines, `.done` markers, retries on network failures), so that it can be tested.
- **`scripts/p3_campaign_chain.sh`, `p3_campaign_watch.sh`**: use the two libraries; no `cygpath`, `powershell`, `winpid` or `Scripts/python.exe` is left in them. Run here on Windows in a scratch data directory: frozen copy, idle priority, preflight, and the end "not run (the queue is disabled)".
- **`scripts/p3_campaign_continue.sh <N>`** (new): the single command that starts a campaign or continues it from wherever it stopped. It starts, detached, whichever of the chain and the watcher is neither running nor finished, and nothing else. Tested here (WMI launch in a scratch data directory).
- **`scripts/p3_campaign_progress.sh <N>`** (new): where a campaign stands, from its logs and files only.
- **Queue switches for a second machine.** `[queue] enabled = false` still stops every chain. The operator can start one campaign explicitly with `GOLGE_QUEUE_ENABLED=1` in the command; the chain writes that into its log. `GOLGE_QUEUE_STANDALONE=1` (in a machine's environment file) drops the wait for the campaign before and the night's start deadline, which have no meaning on a machine that runs one campaign; the free-disk rule stays.

## 3. The three JupyterHub issues

- **Frozen copy and branch check without `.git`.** `scripts/make_kit.sh` writes `ARCHIVE_COMMIT` (commit, short commit, branch) into the code archive. Without a checkout the frozen copy is made from the unpacked files and named by that commit. The watcher takes the branch from the file: main passes; an archive of another branch is refused unless the operator has named that branch for the machine (`GOLGE_ALLOW_BRANCH` in the environment file), and the watcher's log says so.
- **Stale locks.** A lock now records the session it was taken in: host name and the start time of the machine or container (process 1). `golge.campaign.lock.lock_reason` decides and names the reason: a dead process on this host (as before); an earlier session of this host (restart: the process number means nothing); another host name with an earlier session **only where the operator has declared `GOLGE_SINGLE_SESSION=1`** (one server at a time mounts the directory). Otherwise the lock stays "foreign", as before. The chain writes the reason into its log with every lock it moves aside, and a line for every foreign lock it leaves. Locks are still never deleted. Old locks without a session record follow the old rule.
- **Worker planning.** `golge.campaign.runner.free_memory_gb` is the smaller of the host's available memory and what the container's limit leaves (cgroup v2 `memory.max` and `memory.current`, v1 `memory.limit_in_bytes` and `memory.usage_in_bytes`; droppable page cache not counted as use). On the development machine there is no such limit and nothing changes.

## 4. Resuming in short slices

How each step type continues after its process dies, and the test that kills it (`tests/unit/test_resume_after_kill.py`, `test_chain_steps.py`; child processes ended with `os._exit` or killed, synthetic data):

| Step | Its record of what is done | What a kill could leave before | Now | Test |
|---|---|---|---|---|
| The chain between steps | `<step>.done`, written after the step's command ended well | nothing wrong | the marker is written whole or not at all | a chain killed in its second step: the first is skipped, the second runs again, the third runs once |
| Select | no partial record: the step runs again as a whole; its sector indexes were already written under a partial name | - | - | covered by the chain test |
| Fetch | a star's segments table | **a truncated segments table that counted as fetched** | both tables are written under a partial name and renamed; segments last | killed while writing the segments table: the star is fetched again |
| Bases | a CCD-sector's summary, or its basis file | **a truncated basis file that counted as a basis**; a truncated summary that counted as a decision | basis, sidecar, plan, sample, retention table and summary are written whole or not at all | killed while writing the basis: the sector stays pending and is decided on the rerun; killed after the plan: a plan alone decides nothing |
| Search | the manifest (a job is done when the runner has recorded it) | nothing wrong: a job that was running is not recorded | unchanged | the run killed in its second job: the first is not rerun, the second and third are |
| Watcher | its claim | a claim of a dead watcher blocked the reports for good | the claim records its owner's session; a claim of a watcher that is dead and did not finish is taken over, and the log says so | **not tested directly**: the decision is `lock_reason`, which the lock tests cover; the take-over in the shell script was not run |

`golge.data.atomic` holds the helper. **These changes touch what is written, not what is computed**: the self-test below reproduces campaign 2's tables bit for bit with them.

After a server restart nothing starts by itself: there is no scheduler on TIKE (no crontab, no tmux). The operator logs in and runs the one continue command.

## 5. Platform equivalence

- **`configs/equivalence.toml`**: ten campaign-2 stars, fixed, covering single, duo and periodic TCEs, no TCE, QLP only, TESS-SPOC only, both products, cotrended and uncotrended sectors, and the three stars of campaign 2's four survivors; and the limits, stated before any comparison: integer, text and true/false columns and the rows identical; a quantity with its own uncertainty within 0.01 of that uncertainty (the project's criterion: in units of the error, not a relative tolerance); every other number within 1e-9 + 1e-6 |a|. **The limits are argued, not calibrated.**
- **`golge.validation.equivalence`** compares two tables column by column; **`scripts/p3_platform_equivalence.py`** (`reference`, `run`, `compare`; wrapper `p3_platform_equivalence.sh`). `reference` copied the ten stars' inputs and their finished Windows outputs into `<data>/equivalence/reference` (no search run). `run` fetches the ten stars, searches them with the campaign search (the same bases, policy, veto intervals) and compares; exit 0 equivalent, 1 not, 2 not valid (other bases, or a star without output). The verdict is on the TCE tables; the event, detection, duo-candidate and periodic tables are compared and reported beside it.
- **Self-test on the development machine** (2026-12-09, 61 s): the data set of the kit unpacked into an empty scratch data directory, the ten stars fetched and searched there, compared with the reference: **all 152 column comparisons of the five tables give a difference of exactly 0** for all ten stars. So a rerun on the reference platform reproduces campaign 2 exactly with the current code, the travelling data set is enough for the search, and any difference found on Linux comes from the platform.

## 6. Campaign 4 under the cost terms

The queue was ranked again offline (`scripts/p3_campaign_requeue.py`; `docs/reports/p3-campaign-queue-fields.md`, section of 2026-12-09): at most 8 QLP sectors and at most a third of the CCD-sectors at the 30-minute cadence. **campaign-4 is now (120, +75)**, radius 3.0 deg: sectors 20, 26, 40, 47, 53, 60, 73, 74 at its centre (2 of 8 at 30 minutes), 7 seasons, about 2,000 stars by the unchanged target rules; campaign-5 (270, +30); campaign-6 (60, +30). The numbers are those of the field's centre; the ring can add sectors. No basis exists for any of its CCD-sectors: 8 or more are built first. Four workers on TIKE come from night mode in that machine's environment file (4 while 8 GiB of the container's memory are free, 2 below 3 GiB); the worker rule itself is not changed.

## 7. Open points

1. **The kit is made from the unmerged branch.** A campaign started from it runs code that is not on main. The equivalence check is the evidence for the search; the merge is the operator's decision.
2. **`configs/exploratory.toml` enters the configuration hash** like every configuration file except `runtime.toml` and `run_overrides.toml`. Editing a field entry or the queue switch therefore changes the hash of later runs although the search does not read them. The ten stars reproduce exactly all the same, and the hash column is not compared; but a campaign interrupted between two commits that touch that file would search its remaining stars under another hash. Not changed here.
3. **The manifest is a DuckDB file on an NFS home directory.** Not tested; DuckDB's locking on network file systems is the usual risk. The equivalence run writes one and is the first test.
4. **Disk.** The raw cache is held at 20 GB and campaign 4's tables are expected at 2 to 3 GiB; the size of the NFS home was not in the probe's summary. The install prints the free space of the data directory.
5. **What is decided on TIKE must come back**: basis decisions and bases written there exist only there until copied back; two machines deciding CCD-sectors apart would diverge.
6. **`explore-select` and `explore-bases` still accept an empty TIC answer** in the pipeline (`open-questions.md`); the chain's guard covers the bases step only.
7. **Idle shutdown** of the TIKE server: unknown until the 8-hour heartbeat ends; and the usage question to the MAST help desk is open. No campaign starts on TIKE until the operator says so.
