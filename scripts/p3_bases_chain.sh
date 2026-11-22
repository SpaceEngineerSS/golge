#!/bin/bash
# Cotrending bases for the gate (fold 0) and injection stars, option (a)
# (operator, 2026-11-16), built by streaming under the [disk] raw budget.
#
# usage: scripts/p3_bases_chain.sh
#
# Runs `golge gate-bases` (resumable: CCD-sectors with a basis or a recorded
# decision are skipped) until no CCD-sector is pending and the injection
# stars have been fetched (marker <data>/runs/p3_gate_run/i03_fetch.done),
# since their CCD-sectors join the list then. A failed run (MAST or AWS
# outage) is rerun after 30 min; 20 failures in a row stop the chain.
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_bases.log           one line per run, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_bases/run_<n>.log   the full output of each run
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
    GOLGE_FROZEN=1 GOLGE_VENV="$repo/.venv" exec bash "$snap/scripts/$(basename "$0")"
fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_bases"
main="$runs/p3_bases.log"
injection_done="$runs/p3_gate_run/i03_fetch.done"
mkdir -p "$steps"
cd "$repo" || exit 1

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

golge() {
    PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c         "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" "$@"
}
where=$(PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c "import golge; print(golge.__file__)")
note "### CHAIN START BASES (code $(basename "$repo"), golge from $where, free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
# A run.lock left by a stopped run (its process gone) is moved aside, as
# scripts/p3_gate_chain.sh does; a live one stops the run with exit 3.
clear_stale() {
    local lock="$data/campaigns/cotrend/gate_bases/run.lock"
    [ -f "$lock" ] || return 0
    local state
    state=$(PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c "
import json, sys
from pathlib import Path
from golge.campaign.lock import lock_state
print(lock_state(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))))
" "$(cygpath -m "$lock")" 2>/dev/null)
    if [ "$state" = "stale" ]; then
        mkdir -p "$(dirname "$lock")/stale_locks"
        mv "$lock" "$(dirname "$lock")/stale_locks/run.lock.$(date -u +%Y%m%dT%H%M%SZ)"
        note "stale lock moved aside: $lock (its process no longer exists)"
    fi
}
n=$(find "$steps" -name "run_*.log" | wc -l)
failures=0
while :; do
    n=$((n + 1))
    log="$steps/run_$n.log"
    clear_stale
    note "start run $n: golge gate-bases"
    start=$(date +%s)
    golge --log-level WARNING gate-bases > "$log" 2>&1
    rc=$?
    took=$(( $(date +%s) - start ))
    state=$(grep "^status:" "$log" | tail -n 1)
    note "end   run $n (exit $rc, ${took}s): ${state:-no status line}"
    if [ $rc -ne 0 ]; then
        failures=$((failures + 1))
        grep -v -i "warning\|warn(" "$log" | tail -n 3 >> "$main"
        if [ $failures -ge 20 ]; then
            note "### CHAIN FAILED (20 failed runs in a row)"
            exit 1
        fi
        note "rerun in 30 min (failure $failures of 20 in a row)"
        sleep 1800
        continue
    fi
    failures=0
    # DONE needs the frozen option (b) policy too: a run that started before
    # the injection stars existed builds the gate-only list (2026-11-22).
    if echo "$state" | grep -q ", 0 pending" && [ -f "$injection_done" ] \
        && [ -f "$data/campaigns/cotrend/gate_bases/policy.json" ]; then
        note "### CHAIN DONE every needed CCD-sector decided"
        exit 0
    fi
    if echo "$state" | grep -q ", 0 pending"; then
        note "nothing pending; waiting for the injection stars (check again in 30 min)"
        sleep 1800
    fi
done
