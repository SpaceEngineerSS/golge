#!/bin/bash
# Alias development check after the empirical t0_err inflation (operator
# decision, 2026-11-15): information only. The P3.0d benchmark search and its
# alias check (before the inflation) are kept under
# <data>/campaigns/benchmark/stages/p3_before_inflation; the benchmark is then
# searched again with the final pipeline and the alias check rerun.
#
# usage: scripts/p3_alias_after_inflation.sh
# Log: <data>/runs/p3_alias_after_inflation.log ("### DONE" or "### FAILED" last).
set -u
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
bench="$data/campaigns/benchmark"
keep="$bench/stages/p3_before_inflation"
log="$data/runs/p3_alias_after_inflation.log"
cd "$repo" || exit 1
note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }
note "### START (repo $(git rev-parse --short HEAD))"
if [ ! -d "$keep" ]; then
    mkdir -p "$keep"
    cp -p "$bench/alias_devcheck_after.parquet" "$bench/benchmark_results.parquet" "$keep/"
    mv "$bench/search/observed" "$keep/observed"
    note "kept the P3.0d benchmark search and alias check in $keep"
fi
GOLGE_NIGHT_MODE=1 uv run --no-sync golge --log-level WARNING benchmark >> "$log" 2>&1 \
    || { note "### FAILED benchmark"; exit 1; }
uv run --no-sync python scripts/p3_alias_devcheck.py after >> "$log" 2>&1 \
    || { note "### FAILED alias check"; exit 1; }
note "### DONE"
