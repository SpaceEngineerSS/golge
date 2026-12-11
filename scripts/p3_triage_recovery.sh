#!/bin/bash
# Run steps of the triage recovery measurement (scripts/p3_triage_recovery.py;
# docs/reports/p3-triage-recovery.md) from a frozen copy of the commit, at
# idle priority with one BLAS thread, logging to
# <data>/runs/p3_triage_recovery.log. The steps given are run in order and
# the chain stops at the first that fails. Resumable: run it again.
#
# usage: bash scripts/p3_triage_recovery.sh <step> [<step> ...]
#        steps: plan, run, measure, report
set -u
[ "$#" -ge 1 ] || { echo "usage: $0 plan|run|measure|report ..." >&2; exit 2; }
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
snap=$(golge_freeze "$repo" "$data") || exit 2
python=$(golge_python "${GOLGE_VENV:-$repo/.venv}")
export GOLGE_DATA_DIR
GOLGE_DATA_DIR=$(golge_native "$data")
export PYTHONPATH
PYTHONPATH=$(golge_native "$snap/src")
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE
golge_idle
mkdir -p "$data/runs"
log="$data/runs/p3_triage_recovery.log"
cd "$snap" || exit 1
for step in "$@"; do
    echo "$(date -u +%FT%TZ) ### START $step (code $(basename "$snap"))" >> "$log"
    "$python" scripts/p3_triage_recovery.py "$step" >> "$log" 2>&1
    rc=$?
    echo "$(date -u +%FT%TZ) ### END $step exit $rc" >> "$log"
    [ "$rc" -eq 0 ] || exit "$rc"
done
echo "$(date -u +%FT%TZ) ### DONE $*" >> "$log"
