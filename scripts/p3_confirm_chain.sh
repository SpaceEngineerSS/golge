#!/bin/bash
# ADR 0005 confirmatory test of ensemble cotrending on held-out QLP stars.
#
# Hypothesis, sample, design and acceptance are pre-registered in
# docs/decisions/0005 and configs/cotrend.toml [confirm]; the fields and
# CCD-sectors were chosen from metadata and committed before this chain
# downloads anything. The chain only runs the test and applies those rules.
#
# usage: scripts/p3_confirm_chain.sh
#
# Outputs: <data>/campaigns/cotrend/confirm/
#   test_stars.parquet, sample.parquet   test, retention and basis stars
#   stars/                               the test stars as a campaign of their own
#   retention/, bases/, bases_report.parquet   per-CCD-sector retention (gate a) and bases
#   off/, on/                            null searches and flags of the two arms
#   confirm_report.json                  the verdict (pass, fail or inconclusive)
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_confirm.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_confirm/<step>.log   the full output of each step
#   <data>/runs/p3_confirm/<step>.done  marker; a rerun skips steps already done
#
# Night mode for the compute steps only (GOLGE_NIGHT_MODE=1 per command: four
# workers when 8 GiB is free, back to two below 3 GiB); configs/runtime.toml
# is never edited, and the chain is in day mode between and after them. Six
# workers only when the largest peak memory per worker measured so far in
# this test (<step>_memory.jsonl, written by the runner) times six, plus the
# 3 GiB floor, fits in the free memory at the start of the step.
set -u
# Background workload (configs/runtime.toml [process]): Idle priority,
# inherited by every child, one library thread each.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_confirm"
main="$runs/p3_confirm.log"
confirm="$data/campaigns/cotrend/confirm"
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

# The largest per-worker peak memory (GiB) recorded so far in this test, or empty.
peak() {
    cat "$confirm"/manifest_memory.jsonl "$confirm"/*/manifest_memory.jsonl 2>/dev/null \
        | grep -o '"peak_gb": [0-9.]*' | awk '{ if ($2 > m) m = $2 } END { if (m) print m }'
}

night() {
    local measured; measured=$(peak)
    note "night mode ON for this step (GOLGE_NIGHT_MODE=1; measured peak per worker: ${measured:-none} GiB)"
    GOLGE_NIGHT_MODE=1 GOLGE_WORKER_PEAK_GB="$measured" uv run --no-sync golge --log-level WARNING "$@"
}

note "### CHAIN START CONFIRM (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
run c01_sample    0     golge cotrend-confirm-sample
# Exit 4: retention not measurable in more than half of the CCD-sectors; the
# test stops before the null searches, inconclusive on retention (ADR 0005).
run c02_bases     0,4   night cotrend-confirm-bases
note "day mode"
if [ "$(cat "$steps/c02_bases.done")" = "4" ]; then
    run c06_report 4 uv run --no-sync python scripts/p3_confirm_report.py
    finish DONE "ADR 0005 verdict: inconclusive on retention (more than half not measurable); no null search run; day mode" 0
fi
run c03_flags_off 0     golge cotrend-confirm-flags --arm off
run c03_flags_on  0     golge cotrend-confirm-flags --arm on
run c04_far_off   0     night cotrend-confirm-far --arm off
note "day mode"
run c05_far_on    0     night cotrend-confirm-far --arm on
note "day mode restored"
# Exit 0 pass, 3 fail, 4 inconclusive: all are outcomes, not errors.
run c06_report    0,3,4 uv run --no-sync python scripts/p3_confirm_report.py
verdict=$(grep -o "ADR 0005 verdict: [a-z]*" "$steps/c06_report.log" | tail -n 1)
finish DONE "${verdict:-verdict missing, see c06_report.log}; report in campaigns/cotrend/confirm/confirm_report.json; day mode" 0
