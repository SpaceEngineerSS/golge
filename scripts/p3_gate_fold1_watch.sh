#!/bin/bash
# Gate fold 1: start the sealed evaluation and the report when the search
# chain has ended, without a supervising session (operator instruction of
# 2026-12-01).
#
# Waits for the last "### CHAIN" line of <data>/runs/p3_gate_fold1_run.log:
#   "### CHAIN DONE fold 1 searched; evaluation not started (search only)"
#       starts scripts/p3_gate_fold1_run.sh once, from main, without
#       GOLGE_SEARCH_ONLY (its done steps are skipped; it runs gate-evaluate
#       --fold 1, sealed, then gate-report --fold 1), waits for it, and on
#       success writes the report's label beside it;
#   "### CHAIN FAILED ..." or any other "### CHAIN DONE"
#       does nothing and exits;
#   "### CHAIN START ..." (the chain is running)
#       waits, POLL_S between readings, at most MAX_WAIT_S, then exits
#       without starting anything.
#
# Exactly once: the start is claimed by creating the directory
# <data>/runs/p3_gate_fold1_run/watch_launched (creation is atomic). A
# watcher that finds it starts nothing; nothing here ever removes it.
# From main: the chain copies the repository's HEAD, so the repository must
# be on main at that moment; otherwise nothing is started and nothing claimed.
#
# The label: the fitter was merged as it is, with the pilot validation not
# accepted on 1 of 12 tests (ADR 0001). golge gate-report has no label field
# and the pipeline is frozen, so the label is written as
# <gate>/gate_fold1_report_label.txt next to gate_fold1_report.json.
#
# This script reads the chain's log only: no gate output, no manifest.
#
# usage: scripts/p3_gate_fold1_watch.sh      (detached, one instance)
# Log:   <data>/runs/p3_gate_fold1_watch.log
set -u
# Frozen code, as in the chains: run from <data>/code/<commit>.
if [ -z "${GOLGE_WATCH_FROZEN:-}" ]; then
    repo=$(cd "$(dirname "$0")/.." && pwd)
    data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
    commit=$(git -C "$repo" rev-parse --short HEAD)
    snap="$data/code/$commit"
    if [ ! -d "$snap" ]; then
        mkdir -p "$snap.partial" && git -C "$repo" archive HEAD | tar -x -C "$snap.partial" \
            && mv "$snap.partial" "$snap"
    fi
    GOLGE_WATCH_FROZEN=1 GOLGE_WATCH_REPO="$repo" GOLGE_WATCH_COMMIT="$commit" \
        exec bash "$snap/scripts/$(basename "$0")"
fi
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$GOLGE_WATCH_REPO
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
chain="$data/runs/p3_gate_fold1_run.log"
steps="$data/runs/p3_gate_fold1_run"
log="$data/runs/p3_gate_fold1_watch.log"
claim="$steps/watch_launched"
gate="$data/campaigns/gate"

SEARCHED="### CHAIN DONE fold 1 searched; evaluation not started (search only)"
POLL_S=300
MAX_WAIT_S=345600   # 4 days: several times the expected bases and search
LABEL="fitter not accepted by the pilot validation (T14 over-covered at |z| < 1)"

note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }

note "### WATCH START (code $GOLGE_WATCH_COMMIT, pid $(cat /proc/$$/winpid)); waiting for: $SEARCHED"
if [ -d "$claim" ]; then
    note "### WATCH END nothing started: the start was already claimed ($claim)"
    exit 0
fi

start=$(date +%s)
beat=0
while :; do
    last=$(grep -a "### CHAIN " "$chain" 2>/dev/null | tail -n 1)
    case "$last" in
        *"$SEARCHED") break ;;
        *"### CHAIN FAILED"*|*"### CHAIN DONE"*)
            note "### WATCH END nothing started: the chain ended with: $last"
            exit 0 ;;
    esac
    waited=$(( $(date +%s) - start ))
    if [ "$waited" -ge "$MAX_WAIT_S" ]; then
        note "### WATCH END nothing started: no end of the chain after ${waited}s; last: $last"
        exit 0
    fi
    # One line an hour while waiting.
    if [ $(( waited / 3600 )) -ge "$beat" ]; then
        note "waiting (${waited}s); chain: $(tail -n 1 "$chain" 2>/dev/null | cut -c1-120)"
        beat=$(( waited / 3600 + 1 ))
    fi
    sleep "$POLL_S"
done
note "seen: $last"

# The chain has written its last line and is exiting; let it go.
sleep 60
branch=$(git -C "$repo" rev-parse --abbrev-ref HEAD)
if [ "$branch" != "main" ]; then
    note "### WATCH END nothing started: the repository is on '$branch', not main"
    exit 0
fi
if ! mkdir "$claim" 2>/dev/null; then
    note "### WATCH END nothing started: the start was already claimed ($claim)"
    exit 0
fi
head=$(git -C "$repo" rev-parse --short HEAD)
echo "$(date -u +%FT%TZ) claimed by the watcher of $GOLGE_WATCH_COMMIT; chain started from main at $head" > "$claim/claim.txt"
note "start: scripts/p3_gate_fold1_run.sh from main at $head, without GOLGE_SEARCH_ONLY"
env -u GOLGE_SEARCH_ONLY -u GOLGE_FROZEN bash "$repo/scripts/p3_gate_fold1_run.sh"
rc=$?
last=$(grep -a "### CHAIN " "$chain" | tail -n 1)
if [ "$rc" -eq 0 ] && [ -f "$gate/gate_fold1_report.json" ]; then
    {
        echo "Label of gate_fold1_report.json: $LABEL."
        echo "The fitter was merged as it is; the pilot fitter validation was not accepted on 1 of 12 tests:"
        echo "T14 at |z| < 1 is over-covered (errors too wide, the conservative side). See ADR 0001 (docs/decisions/0001-scope.md)."
        echo "Chain started from main at $head; written $(date -u +%FT%TZ)."
    } > "$gate/gate_fold1_report_label.txt"
    note "label written: $gate/gate_fold1_report_label.txt"
fi
note "### WATCH END chain exit $rc; $last"
exit "$rc"
