#!/bin/bash
# Phase 3 validation run (operator decision 2026-11-16): fetch the gate (fold 0)
# and injection stars, then search them as their CCD-sectors' bases are
# decided (bases: scripts/p3_bases_chain.sh, in parallel). No gate statistic
# is computed before every fold 0 star is searched.
#
# usage: scripts/p3_gate_run_chain.sh   (rerun after any stop: done steps are skipped)
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_gate_run.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_gate_run/<step>.log   the full output of each step
#   <data>/runs/p3_gate_run/<step>.done  marker holding the exit code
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
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_gate_run"
main="$runs/p3_gate_run.log"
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

where=$(py -c "import golge; print(golge.__file__)")
note "### CHAIN START GATE RUN (code $(basename "$repo"), golge from $where, free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"

run r01_gate_prepare 0   golge gate-prepare --fold 0
run r02_gate_fetch   0   golge gate-fetch
run i01_select       0   golge injection-select
run i03_fetch        0   golge injection-fetch

# P3.2 and P3.3 searches, round by round, as the bases chain decides
# CCD-sectors (scripts/p3_bases_chain.sh). A round runs the gate search, the
# injection stars' observed search and injection-recovery for every star
# ready by then; a failed command (MAST outage) is noted and retried in the
# next round. The gate is evaluated once, when every fold 0 star is searched
# (gate-evaluate refuses before that, exit 4); injection rounds go on until
# every injection star is done.
export GOLGE_GIT_DIR

# complete <campaign>: 0 when every selected star of the campaign is searched.
complete() {
    py -c "
import json, sys
from pathlib import Path
import pandas as pd
root = Path(sys.argv[1])
status = root / 'search_status.parquet'
if not status.is_file():
    sys.exit(1)
states = pd.read_parquet(status)
done = all((root / 'search' / 'observed' / f'tic{int(t)}_summary.json').is_file() for t in states['tic_id'])
sys.exit(0 if done and (states['state'] == 'ready').all() else 1)
" "$(win "$campaigns/$1")"
}

round=$(find "$steps" -name "round_*_gate.log" | wc -l)
while :; do
    # Held while <steps>/HOLD_SEARCH exists (an open decision; its first line
    # says which). Fetch and selection above are not held.
    if [ -f "$steps/HOLD_SEARCH" ]; then
        note "search rounds held: $(head -n 1 "$steps/HOLD_SEARCH")"
        sleep 1800
        continue
    fi
    round=$((round + 1))
    for part in gate injection inject; do
        case $part in
            gate) cmd=(gate-search) ;;
            injection) cmd=(injection-search) ;;
            inject) cmd=(injection-run) ;;
        esac
        clear_stale
        start=$(date +%s)
        night "${cmd[@]}" > "$steps/round_${round}_$part.log" 2>&1
        rc=$?
        note "round $round ${cmd[*]}: exit $rc, $(( $(date +%s) - start ))s; $(grep -E '^stars:|injection jobs|jobs run now' "$steps/round_${round}_$part.log" | tail -n 1)"
    done
    if [ ! -f "$steps/g10_evaluate.done" ] && complete gate; then
        run g10_evaluate 0,4 golge gate-evaluate --fold 0
        if [ "$(cat "$steps/g10_evaluate.done")" = "4" ]; then
            rm -f "$steps/g10_evaluate.done"
        fi
    fi
    # The report reads the sealed outputs only once gate-evaluate marked the
    # attempt complete (golge.validation.sealed; exit 5 before that).
    if [ -f "$steps/g10_evaluate.done" ] && [ ! -f "$steps/g11_report.done" ]; then
        run g11_report 0 golge gate-report --fold 0 && note "fold 0 gate report written"
    fi
    if [ -f "$steps/g11_report.done" ] && complete injection         && grep -q "^0 jobs run now, 0 failed" "$steps/round_${round}_inject.log"; then
        finish DONE "fold 0 gate report written and every injection star done" 0
    fi
    sleep 1800
done
