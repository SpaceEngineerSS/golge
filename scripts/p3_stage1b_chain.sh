#!/bin/bash
# ADR 0004 extended minimum-N study (B), operator decision 2026-11-04.
#
# Design, criteria and the three outcomes are pre-registered in
# docs/decisions/0004 ("Extended minimum-N study (B), pre-registered") and
# configs/cotrend.toml [stage1b]. This chain only runs the study and applies
# those rules; it changes no rule and does not touch the stage 1 outputs.
#
# usage: scripts/p3_stage1b_chain.sh
#
# Outputs: <data>/campaigns/cotrend/stage1b/
#   sample.parquet            the stage 1 stars plus added stars, up to 540 per CCD-sector
#   study/                    components, retention and ladder per CCD-sector
#   stage1_report.json        the stage 1 criteria applied to B
#   extended_outcome.json     the pre-registered outcome (1, 2 or 3)
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_stage1b.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_stage1b/<step>.log   the full output of each step
#   <data>/runs/p3_stage1b/<step>.done  marker; a rerun skips steps already done
#
# Night mode (operator request for this run): the study steps run with
# GOLGE_NIGHT_MODE=1 (four workers when 8 GiB is free, back to two below
# 3 GiB). The variable is set for those commands only, so the chain is back
# in day mode when they end; configs/runtime.toml is never edited. The sample
# step is network-bound and runs in day mode.
#
# Order as stage 1: retention first; if the pooled retention criterion fails,
# B has pre-registered outcome 3 and the ladder is not run.
set -u
# Background workload (configs/runtime.toml [process]): Idle priority,
# inherited by every child, one library thread each.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_stage1b"
main="$runs/p3_stage1b.log"
mkdir -p "$steps"
cd "$repo" || exit 1

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

finish() {
    note "### CHAIN $1 $2"
    exit "$3"
}

# run <step> <ok-codes> <command...>: run once, log, mark; stop the chain on
# an exit code not in <ok-codes> (comma-separated).
run() {
    local step=$1 ok=$2; shift 2
    if [ -f "$steps/$step.done" ]; then
        note "skip  $step (done earlier)"
        return 0
    fi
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
    note "FAILED $step (exit $rc, ${took}s); last lines:"
    grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
    finish FAILED "at $step" "$rc"
}

golge() { uv run --no-sync golge --log-level WARNING "$@"; }
night() { GOLGE_NIGHT_MODE=1 uv run --no-sync golge --log-level WARNING "$@"; }

note "### CHAIN START STAGE1B (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
run b01_sample      0   golge cotrend-stage1b-sample
note "night mode ON for the study steps (GOLGE_NIGHT_MODE=1 per command)"
run b02_retention   0   night cotrend-study --stage b --part retention
note "day mode restored (night mode ends with the study command)"
# Exit 3: the pooled retention criterion is not met (pre-registered outcome 3).
run b03_ret_check   0,3 golge cotrend-stage1-report --stage b --retention-only
if [ "$(cat "$steps/b03_ret_check.done")" = "3" ]; then
    finish DONE "retention criterion not met: ADR 0004 B pre-registered outcome 3 (stop and report; A is the fallback); ladder not run" 0
fi
note "night mode ON for the study steps (GOLGE_NIGHT_MODE=1 per command)"
run b04_ladder      0   night cotrend-study --stage b --part ladder
note "day mode restored (night mode ends with the study command)"
# Exit 3: stage 1 criteria not all met; the outcome (2 or 3) is in extended_outcome.json.
run b05_report      0,3 golge cotrend-stage1-report --stage b
outcome=$(grep -o "pre-registered outcome [123] ([^)]*)" "$steps/b05_report.log" | tail -n 1)
finish DONE "ADR 0004 B: ${outcome:-outcome missing, see b05_report.log}; report in campaigns/cotrend/stage1b; day mode" 0
