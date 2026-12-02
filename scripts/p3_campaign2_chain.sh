#!/bin/bash
# Exploratory campaign 2 (configs/exploratory.toml [fields.campaign-2];
# operator instruction of 2026-12-02): the target draw, the fetch through the
# indexed path, the missing bases, the search. Every output is exploratory
# ("exploratory, validation incomplete"): nothing is fitted, evaluated or
# exported here. Day mode (2 workers) unless GOLGE_CHAIN_NIGHT=1.
#
# Sequenced after campaign 1 so the two do not compete (operator):
#   - nothing starts before campaign 1's fetch has ended
#     (<data>/runs/p3_campaign1_chain/c01_fetch.done);
#   - the bases wait for campaign 1's bases step (both use the one lock of
#     the bases directory), the search for the end of campaign 1's chain.
#   A campaign 1 chain that has failed releases every wait.
#
# usage: scripts/p3_campaign2_chain.sh   (rerun after any stop: done steps are skipped)
#        GOLGE_CHAIN_NIGHT=1 scripts/p3_campaign2_chain.sh
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_campaign2_chain.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_campaign2_chain/<step>.log   the full output of each step
#   <data>/runs/p3_campaign2_chain/<step>.done  marker holding the exit code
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
steps="$runs/p3_campaign2_chain"
main="$runs/p3_campaign2_chain.log"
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

# complete: 0 when every selected star is ready and has a search summary.
complete() {
    py -c "
import sys
from pathlib import Path
import pandas as pd
root = Path(sys.argv[1])
status = root / 'search_status.parquet'
if not status.is_file():
    sys.exit(1)
states = pd.read_parquet(status)
selection = pd.read_parquet(root / 'selection.parquet')
wanted = {int(t) for t in selection.loc[selection['selected'], 'tic_id']}
if {int(t) for t in states['tic_id']} != wanted:
    sys.exit(1)
done = all((root / 'search' / 'observed' / f'tic{t}_summary.json').is_file() for t in wanted)
sys.exit(0 if done and (states['state'] == 'ready').all() else 1)
" "$(win "$campaigns/campaign-2")"
}

# Search rounds allowed before the chain stops (a round reruns only failed
# or unsearched stars), ROUND_WAIT_S apart.
MAX_ROUNDS=6
ROUND_WAIT_S=600

export GOLGE_GIT_DIR
export GOLGE_CAMPAIGN=campaign-2
first="$runs/p3_campaign1_chain"

# first_ended: 0 when campaign 1's chain has written its last line.
first_ended() {
    grep -a "### CHAIN " "$runs/p3_campaign1_chain.log" 2>/dev/null | tail -n 1 \
        | grep -q "### CHAIN \(DONE\|FAILED\)"
}

# wait_first <what> <marker>: wait until campaign 1's marker exists or its
# chain has ended; one line an hour.
wait_first() {
    local what=$1 marker=$2 waited=0
    until [ -e "$marker" ] || first_ended; do
        [ $((waited % 3600)) -eq 0 ] && note "waiting for campaign 1 ($what)"
        sleep 60
        waited=$((waited + 60))
    done
}
where=$(py -c "import golge; print(golge.__file__)")
note "### CHAIN START CAMPAIGN-2 (${GOLGE_NIGHT_MODE:+night mode, }code $(basename "$repo"), golge from $where, free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"
wait_first "its fetch" "$first/c01_fetch.done"
run c00_select 0 golge explore-select
note "$(tail -n 1 "$steps/c00_select.log" | cut -c1-400)"
run c01_fetch 0 golge explore-fetch
note "$(tail -n 1 "$steps/c01_fetch.log")"
wait_first "its bases" "$first/c02_bases.done"
run c02_bases 0 golge explore-bases
note "$(grep -a 'addendum' "$steps/c02_bases.log" | tail -n 1 | cut -c1-300)"

wait_first "its search" "$first/never"
round=$(find "$steps" -name "round_*_search.log" | wc -l)
until complete; do
    if [ "$round" -ge "$MAX_ROUNDS" ]; then
        finish FAILED "campaign-2 not fully searched after $round rounds" 1
    fi
    [ "$round" -gt 0 ] && sleep "$ROUND_WAIT_S"
    round=$((round + 1))
    clear_stale
    start=$(date +%s)
    golge explore-search > "$steps/round_${round}_search.log" 2>&1
    rc=$?
    note "round $round explore-search: exit $rc, $(( $(date +%s) - start ))s; $(grep -E '^stars:' "$steps/round_${round}_search.log" | tail -n 1)"
done
finish DONE "campaign-2 searched" 0
