#!/bin/bash
# Injection steps (P3.2) now, beside the gate rounds (2026-11-22): the gate
# round's last star (a 43-sector southern CVZ star) holds the round, so the
# observed search of the injection stars and injection-recovery run here.
# Both lock only the injection campaign. Night mode, as the chain's compute
# steps: its rule gives at most 2 workers here unless 8 GiB is free, within
# night mode's 4 with the gate pool's 1 busy. Labelled synthetic throughout.
# The run chain's later rounds skip every job finished here (manifest).
#
# usage: scripts/p3_injection_now.sh
# Log: <data>/runs/p3_injection_now.log ("### DONE" or "### FAILED" last).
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
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
log="$data/runs/p3_injection_now.log"
cd "$repo" || exit 1
note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
golge() {
    PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c \
        "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" --log-level WARNING "$@"
}
measured=$(find "$data/campaigns" -name "*_memory.jsonl" -exec cat {} + 2>/dev/null \
    | grep -o '"peak_gb": [0-9.]*' | awk '{ if ($2 > m) m = $2 } END { if (m) print m }')
export GOLGE_NIGHT_MODE=1 GOLGE_WORKER_PEAK_GB="$measured"
note "### START (code $(basename "$repo"); measured peak per worker ${measured:-none} GiB)"
rc=0
for step in injection-search injection-run; do
    note "start $step"
    golge "$step" >> "$log" 2>&1
    rc=$?
    note "end   $step (exit $rc)"
done
if [ $rc -eq 0 ]; then note "### DONE"; else note "### FAILED (last exit $rc)"; fi
exit $rc
