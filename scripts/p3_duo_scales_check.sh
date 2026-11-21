#!/bin/bash
# Benchmark duo recovery and alias check after the duo depth scales (operator
# decision 2026-11-16, ce43adf): information only. The benchmark search and alias
# check before the change are kept under
# <data>/campaigns/benchmark/stages/p3_before_duo_scales; the stored benchmark
# light curves are searched again (no fetch: golge benchmark --search-only)
# and the alias check rerun.
#
# usage: scripts/p3_duo_scales_check.sh
# Log: <data>/runs/p3_duo_scales_check.log ("### DONE" or "### FAILED" last).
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
bench="$data/campaigns/benchmark"
keep="$bench/stages/p3_before_duo_scales"
log="$data/runs/p3_duo_scales_check.log"
cd "$repo" || exit 1
py() { PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" "$@"; }
golge() {
    PYTHONPATH="$repo/src" "$GOLGE_VENV/Scripts/python.exe" -c \
        "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" --log-level WARNING "$@"
}
note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
note "### START (code $(basename "$repo"))"
if [ ! -d "$keep" ]; then
    mkdir -p "$keep"
    cp -p "$bench/alias_devcheck_after.parquet" "$bench/benchmark_results.parquet" "$keep/"
    mv "$bench/search/observed" "$keep/observed"
    note "kept the benchmark search and alias check before the duo scales in $keep"
fi
GOLGE_NIGHT_MODE=1 golge benchmark --search-only >> "$log" 2>&1 \
    || { note "### FAILED benchmark"; exit 1; }
py scripts/p3_alias_devcheck.py after >> "$log" 2>&1 \
    || { note "### FAILED alias check"; exit 1; }
note "### DONE"
