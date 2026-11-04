#!/bin/bash
# Phase 3 chain, from the stage 1 cotrending study to the pipeline-final review
# (Phase 3 plan, order of work steps 4-5). Runs detached from any interactive
# session; every step logs, writes a marker, and the chain stops at the first
# failed step or unmet ADR 0004 criterion.
#
# usage: scripts/p3_chain.sh
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_chain.log          one line per step start and end, and the
#                                     final "### CHAIN DONE" or "### CHAIN FAILED"
#   <data>/runs/p3_chain/<step>.log   the full output of each step
#   <data>/runs/p3_chain/<step>.done  marker; a rerun skips steps already done
#
# Worker counts follow configs/runtime.toml [campaign] (golge.campaign.runner
# worker_plan): two by day; four only in night mode ([campaign.night_mode],
# enabled on the operator's explicit request), when at least 8 GiB is free at
# a step's start, falling back to two below 3 GiB during it.
#
# The one configuration change it makes, after the stage 2 bases are built, is
# configs/cotrend.toml [apply] enabled = true (left uncommitted for review).
# Phase 2 outputs that the recalibration replaces are moved, never deleted, to
# <data>/campaigns/pilot/stages/p2_final and <data>/campaigns/benchmark/stages/p2_search.
set -u
# Background workload (configs/runtime.toml [process]): this shell and every
# process it starts run at Idle priority (inherited on Windows) with one
# library thread each, so the operator's own programs always come first.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_chain"
main="$runs/p3_chain.log"
pilot="$data/campaigns/pilot"
bench="$data/campaigns/benchmark"
p2="$pilot/stages/p2_final"
preveto="$pilot/stages/p3_preveto"
mkdir -p "$steps"
cd "$repo" || exit 1

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

finish() {
    note "### CHAIN $1 $2"
    exit "$3"
}

# run <step> <command...>: run once, log, mark; stop the chain on failure.
run() {
    local step=$1; shift
    if [ -f "$steps/$step.done" ]; then
        note "skip  $step (done earlier)"
        return 0
    fi
    note "start $step: $*"
    local start; start=$(date +%s)
    "$@" > "$steps/$step.log" 2>&1
    local rc=$?
    local took=$(( $(date +%s) - start ))
    if [ $rc -eq 0 ]; then
        touch "$steps/$step.done"
        note "done  $step (${took}s)"
        return 0
    fi
    if [ $rc -eq 3 ]; then
        note "FAILED $step: ADR 0004 acceptance criteria NOT met (exit 3, ${took}s); see $steps/$step.log"
        finish FAILED "at $step (ADR 0004 criteria not met)" 3
    fi
    note "FAILED $step (exit $rc, ${took}s); last lines:"
    grep -v -i "warning\|nanmedian\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
    finish FAILED "at $step" "$rc"
}

golge() { uv run --no-sync golge --log-level WARNING "$@"; }
py() { uv run --no-sync python "$@"; }
win() { cygpath -m "$1"; }

enable_apply() {
    local cfg=configs/cotrend.toml
    [ "$(grep -c '^enabled = false$' "$cfg")" -eq 1 ] || { echo "expected one 'enabled = false' in $cfg"; return 1; }
    sed -i 's/^enabled = false$/enabled = true/' "$cfg"
    grep -n -A1 '^\[apply\]' "$cfg"; grep -n '^enabled' "$cfg"
}

archive_p2() {
    mkdir -p "$p2/search" "$p2/tables"
    for name in veto_intervals.parquet veto_calibration.parquet star_flags.parquet \
                cross_star_correlations.parquet window_benchmark.parquet \
                window_benchmark_rows.parquet pass_benchmark.parquet pass_benchmark_rows.parquet; do
        [ -f "$pilot/$name" ] && cp -p "$pilot/$name" "$p2/tables/"
    done
    for name in "$pilot"/far_*.parquet; do cp -p "$name" "$p2/tables/"; done
    [ -f "$pilot/veto_intervals.parquet" ] && mv "$pilot/veto_intervals.parquet" "$p2/veto_intervals.parquet"
    for variant in observed inverted; do
        [ -d "$pilot/search/$variant" ] && mv "$pilot/search/$variant" "$p2/search/$variant"
    done
    [ -d "$pilot/far" ] && mv "$pilot/far" "$p2/far"
    ls -R "$p2" | head -n 40
}

keep_preveto() {
    mkdir -p "$preveto"
    for variant in observed inverted; do
        mv "$pilot/search/$variant" "$preveto/$variant" || return 1
    done
    ls "$preveto"
}

archive_benchmark() {
    mkdir -p "$bench/stages/p2_search"
    if [ -d "$bench/search/observed" ]; then
        mv "$bench/search/observed" "$bench/stages/p2_search/observed"
    fi
    ls "$bench/stages/p2_search"
}

note "### CHAIN START (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
# Stage 1 order (operator decision, 2026-11-04): the cheapest decisive ADR 0004
# criterion first. Timed on CCD-sector 59-4-2 (single thread): components and
# method choice about 2 min, the retention test about 1 min, the minimum-N
# subsampling 9 min (PCA) to 50 min (SysRem). If the pooled retention rule
# fails, the subsampling cannot change the outcome, so it is not run. No
# acceptance rule or threshold changed; every part is seeded as before, so
# its numbers equal those of the full study (unit test).
run s00a_stage1_retention golge cotrend-study --part retention
run s00b_retention_check  golge cotrend-stage1-report --retention-only
run s00c_stage1_ladder    golge cotrend-study --part ladder
run s01_stage1_report golge cotrend-stage1-report
run s02_bases         golge cotrend-bases
run s03_enable_apply  enable_apply
run s04_archive_p2    archive_p2
run s05_window        golge detrend --benchmark
run s06_passes        golge detrend --benchmark --passes
run s07_preveto       golge search-campaign --variant observed --variant inverted
run s08_keep_preveto  keep_preveto
run s09_veto          golge veto --events-dir "$(win "$preveto")"
run s10_search        golge search-campaign --variant observed
run s11_flags         golge star-flags
run s12_far           golge far
# t0_err calibration check (operator request, 2026-11-04): labelled-synthetic
# injections into pilot light curves, measured by the search's own masked
# pass; reported for the pipeline-final review, never corrected here.
run s12b_t0cal        golge t0-calibration
run s12c_t0cal_report py scripts/p3_t0_calibration_report.py
run s13_far_accept    py scripts/p3_far_accept.py "$(win "$p2/tables")"
run s14_thresholds    py scripts/p3_thresholds.py
run s15_bench_archive archive_benchmark
run s16_benchmark     golge benchmark
run s17_alias_check   py scripts/p3_alias_devcheck.py after
finish DONE "all steps; ready for the pipeline-final review report" 0
