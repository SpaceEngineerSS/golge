#!/bin/bash
# ADR 0005 confirmatory test of ensemble cotrending, then (on a pass only) the
# P3.0d recalibration of the pilot up to the pipeline-final review.
#
# Hypothesis, sample, design and acceptance are pre-registered in
# docs/decisions/0005 and configs/cotrend.toml [confirm]. The field list is
# chosen from metadata (c00) and committed into the ADR (c00b) before any
# light curve is downloaded (c01). The chain only runs the test and applies
# the pre-registered outcome:
#   pass          cotrending is adopted as confirmed: bases for every pilot
#                 QLP CCD-sector by the same configuration (a01-a02),
#                 [apply] enabled = true committed by the chain (a03), then
#                 the full P3.0d recalibration (a04-a20); stops at the
#                 pipeline-final review.
#   fail          stops after the ADR 0005 report; the fallback (P3b TGLC
#   inconclusive  re-extraction) is not started.
#
# usage: scripts/p3_confirm_chain.sh   (run again after a reboot: done steps are
#                                       skipped, and every step resumes its own work)
#
# Logs (data = GOLGE_DATA_DIR, or %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_confirm.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_confirm/<step>.log   the full output of each step
#   <data>/runs/p3_confirm/<step>.done  marker holding the exit code
#
# Network failures: every MAST and AWS call retries transient errors for about
# 2 h (configs/runtime.toml [network]); a step that still fails on one is
# rerun after 30 min, at most 3 times (run, network_failure).
#
# Resumable: a step with a marker is skipped; a step cut short resumes its own
# work (run manifests skip finished jobs, MAST queries and downloads are
# cached, header lookups are appended). Before every step, a run.lock left by
# a process that no longer exists (a reboot) is moved aside to
# <campaign>/stages/stale_locks/, never deleted.
#
# Compute steps run in night mode (GOLGE_NIGHT_MODE=1 per command: four
# workers when 8 GiB is free, back to two below 3 GiB; configs/runtime.toml is
# never edited). Six workers only when the largest peak memory per worker
# measured so far (<manifest>_memory.jsonl) times six, plus the 3 GiB floor,
# fits in the free memory at the step's start. Idle priority throughout.
set -u
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
runs="$data/runs"
steps="$runs/p3_confirm"
main="$runs/p3_confirm.log"
campaigns="$data/campaigns"
pilot="$campaigns/pilot"
bench="$campaigns/benchmark"
p2="$pilot/stages/p2_final"
preveto="$pilot/stages/p3_preveto"
mkdir -p "$steps"
cd "$repo" || exit 1

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

finish() {
    note "### CHAIN $1 $2"
    exit "$3"
}

# Move run.lock files of dead processes aside (the lock module never removes them).
clear_stale() {
    local lock
    while IFS= read -r lock; do
        local state
        state=$(uv run --no-sync python -c "
import json, sys
from pathlib import Path
from golge.campaign.lock import lock_state
print(lock_state(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))))
" "$(cygpath -m "$lock")" 2>/dev/null)
        if [ "$state" = "stale" ]; then
            local dir; dir=$(dirname "$lock")
            mkdir -p "$dir/stages/stale_locks"
            mv "$lock" "$dir/stages/stale_locks/run.lock.$(date -u +%Y%m%dT%H%M%SZ)"
            note "stale lock moved aside: $lock (its process no longer exists)"
        fi
    done < <(find "$campaigns" -maxdepth 3 -name run.lock 2>/dev/null)
}

# Whether a step's log ends in a transient network failure (MAST or AWS):
# HTTP 429/500/502/503/504, a dropped or reset connection, or a timeout. The
# calls themselves already retry for about 2 h (configs/runtime.toml [network]).
network_failure() {
    grep -v -i "warning" "$1" | tail -n 40 | grep -E -q \
        "HTTP (429|500|502|503|504)|(429|500|502|503|504) (Server|Client) Error|Bad Gateway|Service Unavailable|Gateway Time-?out|Internal Server Error|Too Many Requests|ConnectionError|ConnectionResetError|RemoteDisconnected|Connection aborted|Read timed out|ReadTimeout|ConnectTimeout|TimeoutError|Timeout limit of|no response from|RemoteServiceError"
}

# Chain-level retries of a step that failed on a network error, NET_WAIT_S apart.
NET_RETRIES=3
NET_WAIT_S=1800

# run <step> <ok-codes> <command...>: run once, log, mark; stop the chain on
# an exit code not in <ok-codes> (comma-separated). A failure classified as a
# network failure is rerun after NET_WAIT_S, at most NET_RETRIES times (the
# step resumes its own work); each attempt's log is kept as <step>.log.<n>.
run() {
    local step=$1 ok=$2; shift 2
    if [ -f "$steps/$step.done" ]; then
        note "skip  $step (done earlier)"
        return 0
    fi
    local tries=0
    while :; do
        clear_stale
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
        if network_failure "$steps/$step.log" && [ "$tries" -lt "$NET_RETRIES" ]; then
            tries=$((tries + 1))
            cp "$steps/$step.log" "$steps/$step.log.$tries"
            note "network failure in $step (exit $rc, ${took}s): $(grep -v -i warning "$steps/$step.log" | grep -E -o "HTTP [0-9]{3}|[0-9]{3} (Server|Client) Error[^:]*|Bad Gateway|ConnectionError|ConnectionResetError|RemoteDisconnected|TimeoutError|Timeout limit of [0-9]+|no response from [^ ]*" | tail -n 1); retry $tries of $NET_RETRIES in $((NET_WAIT_S / 60)) min (log kept as $step.log.$tries)"
            sleep "$NET_WAIT_S"
            continue
        fi
        note "FAILED $step (exit $rc, ${took}s); last lines:"
        grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
        finish FAILED "at $step" "$rc"
    done
}

golge() { uv run --no-sync golge --log-level WARNING "$@"; }
py() { uv run --no-sync python "$@"; }
win() { cygpath -m "$1"; }

# The largest per-worker peak memory (GiB) recorded so far, or empty.
peak() {
    find "$campaigns" -name "*_memory.jsonl" -exec cat {} + 2>/dev/null \
        | grep -o '"peak_gb": [0-9.]*' | awk '{ if ($2 > m) m = $2 } END { if (m) print m }'
}

night() {
    local measured; measured=$(peak)
    echo "night mode for this command (measured peak per worker: ${measured:-none} GiB)"
    GOLGE_NIGHT_MODE=1 GOLGE_WORKER_PEAK_GB="$measured" uv run --no-sync golge --log-level WARNING "$@"
}

# commit <message> <paths...>: commit through the pre-commit gate, if anything changed.
commit() {
    local message=$1; shift
    git add -- "$@" || return 1
    if git diff --cached --quiet; then
        echo "nothing to commit (already committed)"
        return 0
    fi
    git commit -q -m "$message" && git log --oneline -1
}

record_fields() {
    py scripts/p3_confirm_record_fields.py || return 1
    commit "Record the ADR 0005 fields and CCD-sectors chosen by the field rule" \
        docs/decisions/0005-cotrending-confirmatory-test.md
}

enable_apply() {
    local cfg=configs/cotrend.toml
    sed -i '/^\[apply\]/,/^\[/ s/^enabled = false$/enabled = true/' "$cfg"
    sed -n '/^\[apply\]/,/^\[/p' "$cfg" | grep -q '^enabled = true$' || { echo "[apply] not enabled"; return 1; }
    commit "Adopt ensemble cotrending for QLP as ADR 0005 confirmed it" "$cfg"
}

archive_p2() {
    mkdir -p "$p2/search" "$p2/tables"
    for name in veto_intervals.parquet veto_calibration.parquet star_flags.parquet \
                cross_star_correlations.parquet window_benchmark.parquet \
                window_benchmark_rows.parquet pass_benchmark.parquet pass_benchmark_rows.parquet; do
        [ -f "$pilot/$name" ] && [ ! -f "$p2/tables/$name" ] && cp -p "$pilot/$name" "$p2/tables/"
    done
    for name in "$pilot"/far_*.parquet; do
        [ -f "$name" ] && [ ! -f "$p2/tables/$(basename "$name")" ] && cp -p "$name" "$p2/tables/"
    done
    if [ -f "$pilot/veto_intervals.parquet" ] && [ ! -f "$p2/veto_intervals.parquet" ]; then
        mv "$pilot/veto_intervals.parquet" "$p2/veto_intervals.parquet"
    fi
    for variant in observed inverted; do
        if [ -d "$pilot/search/$variant" ] && [ ! -d "$p2/search/$variant" ]; then
            mv "$pilot/search/$variant" "$p2/search/$variant"
        fi
    done
    if [ -d "$pilot/far" ] && [ ! -d "$p2/far" ]; then mv "$pilot/far" "$p2/far"; fi
    ls -R "$p2" | head -n 40
}

keep_preveto() {
    mkdir -p "$preveto"
    for variant in observed inverted; do
        if [ -d "$pilot/search/$variant" ] && [ ! -d "$preveto/$variant" ]; then
            mv "$pilot/search/$variant" "$preveto/$variant" || return 1
        fi
    done
    ls "$preveto"
}

archive_benchmark() {
    mkdir -p "$bench/stages/p2_search"
    if [ -d "$bench/search/observed" ] && [ ! -d "$bench/stages/p2_search/observed" ]; then
        mv "$bench/search/observed" "$bench/stages/p2_search/observed"
    fi
    ls "$bench/stages/p2_search"
}

note "### CHAIN START CONFIRM (repo $(git rev-parse --short HEAD), free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"

# Preflight at every launch, before any step: every configuration key the steps
# read must exist (golge.cotrend.preflight); a missing one stops the chain here.
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"

# ADR 0005: fields from metadata, committed before any light-curve download.
run c00_fields     0     py scripts/p3_confirm_fields.py
run c00b_record    0     record_fields
run c01_sample     0     golge cotrend-confirm-sample
# Exit 4: retention not measurable in more than half of the CCD-sectors; the
# test stops before the null searches, inconclusive on retention.
run c02_bases      0,4   night cotrend-confirm-bases
if [ "$(cat "$steps/c02_bases.done")" = "4" ]; then
    run c06_report 4 py scripts/p3_confirm_report.py
    finish DONE "ADR 0005 verdict: inconclusive on retention (more than half not measurable); no null search run; fallback not started" 0
fi
run c03_flags_off  0     night cotrend-confirm-flags --arm off
run c03_flags_on   0     night cotrend-confirm-flags --arm on
run c04_far_off    0     night cotrend-confirm-far --arm off
run c05_far_on     0     night cotrend-confirm-far --arm on
# Exit 0 pass, 3 fail, 4 inconclusive: all are outcomes, not errors.
run c06_report     0,3,4 py scripts/p3_confirm_report.py
case "$(cat "$steps/c06_report.done")" in
    3) finish DONE "ADR 0005 verdict: fail; report in campaigns/cotrend/confirm/confirm_report.json; fallback (P3b TGLC re-extraction) not started" 0 ;;
    4) finish DONE "ADR 0005 verdict: inconclusive; report in campaigns/cotrend/confirm/confirm_report.json; nothing adopted, fallback not started" 0 ;;
esac
note "ADR 0005 verdict: pass; adopting cotrending and running the P3.0d recalibration"

# Adoption: bases for every pilot QLP CCD-sector by the confirmed configuration.
# The pilot and benchmark tables are rebuilt first (no network, sha256
# checked): adoption reads the pilot's QLP sectors from them, and tables from
# before P3.0d lack the orbit and background columns (a01 failed on that,
# 2026-11-14T17:53Z).
run a05_reingest     0   golge reingest
run a05b_reingest_bm 0   golge reingest --campaign benchmark
run a01_adopt_sample 0   golge cotrend-adopt-sample
run a02_adopt_bases  0   night cotrend-adopt-bases
run a03_enable_apply 0   enable_apply
# P3.0d recalibration of the pilot (Phase 3 plan), on the final pipeline.
run a04_archive_p2   0   archive_p2
run a06_window       0   night detrend --benchmark
run a07_passes       0   night detrend --benchmark --passes
run a08_preveto      0   night search-campaign --variant observed --variant inverted
run a09_keep_preveto 0   keep_preveto
run a10_veto         0   golge veto --events-dir "$(win "$preveto")"
run a11_search       0   night search-campaign --variant observed
run a12_flags        0   night star-flags
run a13_far          0   night far
run a14_t0cal        0   night t0-calibration
run a15_t0cal_report 0   py scripts/p3_t0_calibration_report.py
# The ADR 0004 comparison with Phase 2 is reported, not gated (ADR 0005 decides).
run a16_far_vs_p2    0,3 py scripts/p3_far_accept.py "$(win "$p2/tables")"
run a17_thresholds   0   py scripts/p3_thresholds.py
run a18_bench_archive 0  archive_benchmark
run a19_benchmark    0   night benchmark
run a20_alias_check  0   py scripts/p3_alias_devcheck.py after
finish DONE "ADR 0005 passed; cotrending adopted; P3.0d recalibration complete: ready for the pipeline-final review report" 0
