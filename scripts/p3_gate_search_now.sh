#!/bin/bash
# Gate (fold 0) search of the stars that are ready now, in parallel with the
# injection fetch (operator, 2026-11-22). The search is CPU-bound and the
# fetch network-bound; the search locks only the gate campaign. Stars with a
# QLP sector wait for the frozen basis policy (golge.validation.run), so this
# searches the stars that need no QLP basis. No gate statistic is computed.
# The run chain's later rounds skip every job finished here (manifest).
#
# usage: scripts/p3_gate_search_now.sh
# Log: <data>/runs/p3_gate_search_now.log ("### DONE" or "### FAILED" last).
set -u
# Frozen code, as scripts/p3_bases_chain.sh.
if [ -z "${GOLGE_FROZEN:-}" ]; then
    repo=$(cd "$(dirname "$0")/.." && pwd)
    data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
    commit=$(git -C "$repo" rev-parse --short HEAD)
    snap="$data/code/$commit"
    if [ ! -d "$snap" ]; then
        mkdir -p "$snap.partial" && git -C "$repo" archive HEAD | tar -x -C "$snap.partial" && mv "$snap.partial" "$snap"
    fi
    GOLGE_FROZEN=1 GOLGE_VENV="$repo/.venv" exec bash "$snap/scripts/$(basename "$0")"
fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
log="$data/runs/p3_gate_search_now.log"
cd "$repo" || exit 1
note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
note "### START (code $(basename "$repo"))"
PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c \
    "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" \
    --log-level WARNING gate-search >> "$log" 2>&1
rc=$?
if [ $rc -eq 0 ]; then note "### DONE gate-search (exit 0)"; else note "### FAILED gate-search (exit $rc)"; fi
exit $rc
