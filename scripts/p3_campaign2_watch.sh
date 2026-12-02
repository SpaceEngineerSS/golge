#!/bin/bash
# Exploratory campaign 2: write the first-look report when the chain has
# searched every star, without a supervising session (operator instruction
# of 2026-12-02).
#
# Waits for the last "### CHAIN" line of <data>/runs/p3_campaign2_chain.log:
#   "### CHAIN DONE campaign-2 searched"
#       runs scripts/p3_campaign1_first_look.py campaign-2 once, from main (the working
#       tree's script and golge, so the report code may be committed while
#       the search runs);
#   "### CHAIN FAILED ..." or any other "### CHAIN DONE": does nothing;
#   "### CHAIN START ...": waits, POLL_S between readings, at most MAX_WAIT_S.
#
# Exactly once: the start is claimed by creating the directory
# <data>/runs/p3_campaign2_chain/watch_launched (atomic); nothing here
# removes it. Nothing is started unless the repository is on main.
#
# usage: scripts/p3_campaign2_watch.sh      (detached, one instance)
# Log:   <data>/runs/p3_campaign2_watch.log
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
chain="$data/runs/p3_campaign2_chain.log"
steps="$data/runs/p3_campaign2_chain"
log="$data/runs/p3_campaign2_watch.log"
claim="$steps/watch_launched"

SEARCHED="### CHAIN DONE campaign-2 searched"
POLL_S=300
MAX_WAIT_S=345600   # 4 days: several times the expected bases and search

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
echo "$(date -u +%FT%TZ) claimed by the watcher of $GOLGE_WATCH_COMMIT; first look started from main at $head" > "$claim/claim.txt"
note "start: scripts/p3_campaign1_first_look.py from main at $head"
if [ ! -f "$repo/scripts/p3_campaign1_first_look.py" ]; then
    note "### WATCH END the first-look script is not in the repository at $head"
    exit 1
fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
cd "$repo" || exit 1
PYTHONPATH="$repo/src" "$repo/.venv/Scripts/python.exe" scripts/p3_campaign1_first_look.py campaign-2 \
    > "$steps/first_look.log" 2>&1
rc=$?
note "### WATCH END first look exit $rc; $(tail -n 1 "$steps/first_look.log" | cut -c1-200)"
exit "$rc"
