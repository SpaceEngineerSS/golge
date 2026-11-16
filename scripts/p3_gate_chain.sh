#!/bin/bash
# Phase 3 gate (P3.1-P3.3), after the pipeline-final review (operator,
# 2026-11-15): the gate pool and its frozen folds, injection-recovery, and the
# gate on fold 1 (index 0). Stops at the gate report.
#
# usage: scripts/p3_gate_chain.sh   (rerun after any stop: done steps are skipped)
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_gate.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_gate/<step>.log   the full output of each step
#   <data>/runs/p3_gate/<step>.done  marker holding the exit code
#
# Same robustness as scripts/p3_confirm_chain.sh: preflight of the
# configuration, stale locks moved aside, network failures rerun after 30 min
# (3 times), night mode with the measured-memory rule for compute steps, Idle
# priority throughout.
set -u
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_gate"
main="$runs/p3_gate.log"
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
        state=$(uv run --no-sync python -c "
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
            note "network failure in $step (exit $rc, ${took}s): $(grep -v -i warning "$steps/$step.log" | grep -E -o "HTTP [0-9]{3}|[0-9]{3} (Server|Client) Error[^:]*|Bad Gateway|ConnectionError|ConnectionResetError|RemoteDisconnected|TimeoutError|Timeout limit of [0-9]+|no response from [^ ]*" | tail -n 1); retry $tries of $NET_RETRIES in $((NET_WAIT_S / 60)) min (log kept as $step.log.$tries)"
            sleep "$NET_WAIT_S"
            continue
        fi
        note "FAILED $step (exit $rc, ${took}s); last lines:"
        grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
        finish FAILED "at $step" "$rc"
    done
}

golge() { uv run --no-sync golge --log-level WARNING "$@"; }
py() { uv run --no-sync python "$@"; }
win() { cygpath -m "$1"; }

# The largest per-worker peak memory (GiB) recorded so far, or empty.
peak() {
    find "$campaigns" -name "*_memory.jsonl" -exec cat {} + 2>/dev/null \
        | grep -o '"peak_gb": [0-9.]*' | awk '{ if ($2 > m) m = $2 } END { if (m) print m }'
}

night() {
    local measured; measured=$(peak)
    echo "night mode for this command (measured peak per worker: ${measured:-none} GiB)"
    GOLGE_NIGHT_MODE=1 GOLGE_WORKER_PEAK_GB="$measured" uv run --no-sync golge --log-level WARNING "$@"
}

# commit <message> <paths...>: commit through the pre-commit gate, if anything changed.
commit() {
    local message=$1; shift
    git add -- "$@" || return 1
    if git diff --cached --quiet; then
        echo "nothing to commit (already committed)"
        return 0
    fi
    git commit -q -m "$message" && git log --oneline -1
}

record_folds() {
    py scripts/p3_gate_record_folds.py || return 1
    commit "Record the frozen gate folds and their sha256" configs/validation.toml
}

note "### CHAIN START GATE (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"

# P3.1: pool and frozen folds, committed before any gate star is searched.
run g01_pool         0   golge gate-pool
run g02_freeze       0   golge gate-freeze
run g03_record_folds 0   record_folds
finish DONE "gate sample frozen; injection and gate steps follow in a later version of this chain" 0
