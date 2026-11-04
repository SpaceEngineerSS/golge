#!/bin/bash
# ADR 0004 DIAGNOSTIC false-alarm chain (operator decision, 2026-11-04, option C).
#
# DIAGNOSTIC ONLY. ADR 0004 stage 1 was not accepted (minimum-stars criterion,
# docs/decisions/0004). This chain measures whether cotrending with the bases
# the stage 2 rules give (SysRem, k = 9, 200 stars) lowers the QLP false-alarm
# rate. Its numbers are no acceptance decision and set no threshold;
# configs/cotrend.toml [apply] enabled stays false (the switch travels with
# each diagnostic job), and no pilot output is touched.
#
# usage: scripts/p3_diag_chain.sh
#
# Outputs: <data>/campaigns/cotrend/diagnostic/{stage2,bases,off,on}
#   off: current code without cotrending (control: separates cotrending from
#        the code changes since Phase 2); on: with the diagnostic bases.
#   diagnostic_far_report.json: QLP single and duo FAR at SNR 12, 20, 40 for
#   P2, off and on, flag counts, and the split by stage 1 class.
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_diag.log           one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_diag/<step>.log    the full output of each step
#   <data>/runs/p3_diag/<step>.done   marker; a rerun skips steps already done
#
# Order: the cheap control flags first, then the bases (download), then the
# cotrended arm and an interim report, so the main comparison against P2 is
# available before the control FAR finishes.
set -u
# Background workload (configs/runtime.toml [process]): Idle priority,
# inherited by every child, one library thread each, two workers by day.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_diag"
main="$runs/p3_diag.log"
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
    note "FAILED $step (exit $rc, ${took}s); last lines:"
    grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
    finish FAILED "at $step" "$rc"
}

golge() { uv run --no-sync golge --log-level WARNING "$@"; }
py() { uv run --no-sync python "$@"; }

note "### CHAIN START DIAGNOSTIC (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
run d01_flags_off  golge star-flags --diagnostic off
run d02_bases      golge cotrend-bases --diagnostic
run d03_flags_on   golge star-flags --diagnostic on
run d04_far_on     golge far --diagnostic on
run d05_report_on  py scripts/p3_diag_far.py
run d06_far_off    golge far --diagnostic off
run d07_report     py scripts/p3_diag_far.py
finish DONE "all steps; diagnostic report in campaigns/cotrend/diagnostic/diagnostic_far_report.json (DIAGNOSTIC, not an acceptance decision)" 0
