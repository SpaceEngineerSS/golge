#!/bin/bash
# Gate fold 1: search, sealed evaluation and report (operator instruction of
# 2026-12-01). Runs after scripts/p3_gate_fold1_fetch.sh and after the list
# of fold 1's QLP star-sector states is frozen
# (scripts/p3_gate_fold1_bases.py --freeze) with the chosen path in ADR 0001.
# Fast path: existing bases, the rest uncotrended with the uncotrended
# thresholds. Below the 50 % threshold: golge gate-bases first builds the
# frozen build list (policy_fold1.json); nothing is searched until every
# CCD-sector of that list is decided. Day mode (2 workers) unless the
# operator asks for night mode with GOLGE_CHAIN_NIGHT=1.
#
# usage: scripts/p3_gate_fold1_run.sh   (rerun after any stop: done steps are skipped)
#        GOLGE_SEARCH_ONLY=1 scripts/p3_gate_fold1_run.sh
#            stops when every star is searched. The search does not use the
#            fitter, so it may run while the fitter validation is still
#            running; the evaluation (which fits) is started afterwards,
#            without the variable, from the commit holding the validated fitter.
#        GOLGE_CHAIN_NIGHT=1 scripts/p3_gate_fold1_run.sh
#            night mode, only on the operator's explicit instruction: every
#            step runs with GOLGE_NIGHT_MODE=1, that is four workers when
#            8 GiB is free at the step's start and back to two below 3 GiB
#            (configs/runtime.toml [campaign.night_mode]; running jobs are
#            never stopped). The measured peak is not passed, so never six.
#            Operational only: no search or gate setting changes.
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_gate_fold1_run.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_gate_fold1_run/<step>.log   the full output of each step
#   <data>/runs/p3_gate_fold1_run/<step>.done  marker holding the exit code
set -u
# Frozen code: the chain runs from a copy of the commit it was started at
# (<data>/code/<commit>, from git archive), so later edits to the working
# tree never reach a running step. The main environment's Python imports
# golge from that copy (PYTHONPATH precedes the editable install).
if [ -z "${GOLGE_FROZEN:-}" ]; then
    repo=$(cd "$(dirname "$0")/.." && pwd)
    data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
    commit=$(git -C "$repo" rev-parse --short HEAD)
    snap="$data/code/$commit"
    if [ ! -d "$snap" ]; then
        mkdir -p "$snap.partial" && git -C "$repo" archive HEAD | tar -x -C "$snap.partial"             && mv "$snap.partial" "$snap"
    fi
    GOLGE_FROZEN=1 GOLGE_VENV="$repo/.venv" GOLGE_GIT_DIR="$repo/.git" exec bash "$snap/scripts/$(basename "$0")"
fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
[ "${GOLGE_CHAIN_NIGHT:-}" = "1" ] && export GOLGE_NIGHT_MODE=1
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_gate_fold1_run"
main="$runs/p3_gate_fold1_run.log"
campaigns="$data/campaigns"
pilot="$campaigns/pilot"
bench="$campaigns/benchmark"
p2="$pilot/stages/p2_final"
preveto="$pilot/stages/p3_preveto"
mkdir -p "$steps"
cd "$repo" || exit 1

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

finish() {
    note "### CHAIN $1 $2"
    exit "$3"
}

# Move run.lock files of dead processes aside (the lock module never removes them).
clear_stale() {
    local lock
    while IFS= read -r lock; do
        local state
        state=$(py -c "
import json, sys
from pathlib import Path
from golge.campaign.lock import lock_state
print(lock_state(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))))
" "$(cygpath -m "$lock")" 2>/dev/null)
        if [ "$state" = "stale" ]; then
            local dir; dir=$(dirname "$lock")
            mkdir -p "$dir/stages/stale_locks"
            mv "$lock" "$dir/stages/stale_locks/run.lock.$(date -u +%Y%m%dT%H%M%SZ)"
            note "stale lock moved aside: $lock (its process no longer exists)"
        fi
    done < <(find "$campaigns" -maxdepth 3 -name run.lock 2>/dev/null)
}

# Whether a step's log ends in a transient network failure (MAST or AWS):
# HTTP 429/500/502/503/504, a dropped or reset connection, or a timeout. The
# calls themselves already retry for about 2 h (configs/runtime.toml [network]).
network_failure() {
    grep -v -i "warning" "$1" | tail -n 40 | grep -E -q \
        "HTTP (429|500|502|503|504)|(429|500|502|503|504) (Server|Client) Error|Bad Gateway|Service Unavailable|Gateway Time-?out|Internal Server Error|Too Many Requests|ConnectionError|ConnectionResetError|RemoteDisconnected|Connection aborted|Read timed out|ReadTimeout|ConnectTimeout|TimeoutError|Timeout limit of|no response from|RemoteServiceError"
}

# Chain-level retries of a step that failed on a network error, NET_WAIT_S apart.
NET_RETRIES=3
NET_WAIT_S=1800

# run <step> <ok-codes> <command...>: run once, log, mark; stop the chain on
# an exit code not in <ok-codes> (comma-separated). A failure classified as a
# network failure is rerun after NET_WAIT_S, at most NET_RETRIES times (the
# step resumes its own work); each attempt's log is kept as <step>.log.<n>.
run() {
    local step=$1 ok=$2; shift 2
    if [ -f "$steps/$step.done" ]; then
        note "skip  $step (done earlier)"
        return 0
    fi
    local tries=0
    while :; do
        clear_stale
        note "start $step: $*"
        local start; start=$(date +%s)
        "$@" > "$steps/$step.log" 2>&1
        local rc=$?
        local took=$(( $(date +%s) - start ))
        if [[ ",$ok," == *",$rc,"* ]]; then
            echo "$rc" > "$steps/$step.done"
            note "done  $step (exit $rc, ${took}s)"
            return 0
        fi
        if network_failure "$steps/$step.log" && [ "$tries" -lt "$NET_RETRIES" ]; then
            tries=$((tries + 1))
            cp "$steps/$step.log" "$steps/$step.log.$tries"
            note "network failure in $step (exit $rc, ${took}s): $(grep -v -i warning "$steps/$step.log" | grep -E -o "HTTP [0-9]{3}|[0-9]{3} (Server|Client) Error[^:]*|Bad Gateway|ConnectionError|ConnectionResetError|RemoteDisconnected|TimeoutError|Timeout limit of [0-9]+|no response from [^ ]*|RemoteServiceError" | tail -n 1); retry $tries of $NET_RETRIES in $((NET_WAIT_S / 60)) min (log kept as $step.log.$tries)"
            sleep "$NET_WAIT_S"
            continue
        fi
        note "FAILED $step (exit $rc, ${took}s); last lines:"
        grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
        finish FAILED "at $step" "$rc"
    done
}

golge() {
    PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c         "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" --log-level WARNING "$@"
}
py() { PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" "$@"; }
win() { cygpath -m "$1"; }

# The largest per-worker peak memory (GiB) recorded so far, or empty.
peak() {
    find "$campaigns" -name "*_memory.jsonl" -exec cat {} + 2>/dev/null \
        | grep -o '"peak_gb": [0-9.]*' | awk '{ if ($2 > m) m = $2 } END { if (m) print m }'
}

night() {
    local measured; measured=$(peak)
    echo "night mode for this command (measured peak per worker: ${measured:-none} GiB)"
    GOLGE_NIGHT_MODE=1 GOLGE_WORKER_PEAK_GB="$measured" golge "$@"
}

# complete: 0 when every fold 1 star is ready and searched.
# search_status.parquet is written by gate-search and is fold 0's until the
# first fold 1 round: it counts only when its stars are exactly the current
# selection's. A summary counts only when it is newer than the frozen fold 1
# list (stages/fold1_bases.json, written before any fold 1 search): stars
# that are also in fold 0 still have their fold 0 summaries. Without these
# two conditions the chain of 2026-12-02 took fold 0's status for fold 1's
# and searched nothing (gate-evaluate then refused: exit 4, nothing computed).
complete() {
    py -c "
import sys
from pathlib import Path
import pandas as pd
root = Path(sys.argv[1])
status = root / 'search_status.parquet'
frozen = root / 'stages' / 'fold1_bases.json'
if not status.is_file() or not frozen.is_file():
    sys.exit(1)
states = pd.read_parquet(status)
wanted = {int(t) for t in pd.read_parquet(root / 'selection.parquet')['tic_id']}
if {int(t) for t in states['tic_id']} != wanted:
    sys.exit(1)
since = frozen.stat().st_mtime
summaries = [root / 'search' / 'observed' / f'tic{t}_summary.json' for t in wanted]
done = all(f.is_file() and f.stat().st_mtime > since for f in summaries)
sys.exit(0 if done and (states['state'] == 'ready').all() else 1)
" "$(win "$campaigns/gate")"
}

# Search rounds allowed before the chain stops (a round reruns only failed
# or unsearched stars), ROUND_WAIT_S apart.
MAX_ROUNDS=8
ROUND_WAIT_S=1800

export GOLGE_GIT_DIR
where=$(py -c "import golge; print(golge.__file__)")
note "### CHAIN START GATE FOLD 1 RUN (${GOLGE_NIGHT_MODE:+night mode, }code $(basename "$repo"), golge from $where, free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"

# The frozen build list, if any (resumable; nothing to do under the fast path).
run b01_gate_bases 0 golge gate-bases
# The frozen list of fold 1's QLP star-sector states must exist, its build
# list must be decided, and the rest must still describe the bases on disk;
# otherwise nothing is searched.
run s00_bases_check 0 py scripts/p3_gate_fold1_bases.py --check

# Held while <steps>/HOLD_SEARCH exists (its first line says why). The bases
# above are not held.
while [ -f "$steps/HOLD_SEARCH" ]; do
    note "search held: $(head -n 1 "$steps/HOLD_SEARCH")"
    sleep 1800
done

round=$(find "$steps" -name "round_*_gate.log" | wc -l)
until complete; do
    if [ "$round" -ge "$MAX_ROUNDS" ]; then
        finish FAILED "fold 1 not fully searched after $round rounds" 1
    fi
    [ "$round" -gt 0 ] && sleep "$ROUND_WAIT_S"
    round=$((round + 1))
    clear_stale
    py scripts/p3_gate_fold1_bases.py --check > "$steps/round_${round}_check.log" 2>&1 \
        || finish FAILED "the bases on disk do not match the frozen fold 1 list" 1
    start=$(date +%s)
    golge gate-search > "$steps/round_${round}_gate.log" 2>&1
    rc=$?
    note "round $round gate-search: exit $rc, $(( $(date +%s) - start ))s; $(grep -E '^stars:' "$steps/round_${round}_gate.log" | tail -n 1)"
done
note "every fold 1 star searched"
if [ -n "${GOLGE_SEARCH_ONLY:-}" ]; then
    finish DONE "fold 1 searched; evaluation not started (search only)" 0
fi

# Sealed: gate-evaluate writes only into the attempt's sealed directory and
# computes no statistic; gate-report is the only reader.
run g10_evaluate 0 golge gate-evaluate --fold 1
run g11_report   0 golge gate-report --fold 1
finish DONE "fold 1 gate report written" 0
