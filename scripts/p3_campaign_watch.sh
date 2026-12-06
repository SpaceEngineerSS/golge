#!/bin/bash
# One exploratory campaign of the queue: write the first-look report and the
# triage when the chain has searched every star, without a supervising
# session (operator instruction of 2026-12-06).
#
# Waits for the last "### CHAIN" line of <data>/runs/p3_campaign<N>_chain.log:
#   "### CHAIN DONE campaign-N searched"
#       runs scripts/p3_campaign1_first_look.py campaign-N, then
#       scripts/p3_campaign_triage.py campaign-N, once, from main (the
#       working tree's scripts and golge, so the report code may be committed
#       while the search runs); both write under <data>/previews/campaign-N/;
#   "### CHAIN FAILED ..." or any other "### CHAIN DONE" (a campaign that
#       was not started): does nothing;
#   "### CHAIN START ...": waits, POLL_S between readings, at most MAX_WAIT_S.
#
# Exactly once: the start is claimed by creating the directory
# <data>/runs/p3_campaign<N>_chain/watch_launched (atomic); nothing here
# removes it. Nothing is started unless the repository is on main.
#
# usage: scripts/p3_campaign_watch.sh <N>      (detached, one instance per campaign)
# Log:   <data>/runs/p3_campaign<N>_watch.log  (ends with "### WATCH END ...")
set -u
case "${1:-}" in
    ''|*[!0-9]*) echo "usage: $0 <campaign number>" >&2; exit 2 ;;
esac
number=$1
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
        exec bash "$snap/scripts/$(basename "$0")" "$number"
fi
powershell.exe -NoProfile -Command "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'Idle'" > /dev/null 2>&1
repo=$GOLGE_WATCH_REPO
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
name="campaign-$number"
chain="$data/runs/p3_campaign${number}_chain.log"
steps="$data/runs/p3_campaign${number}_chain"
log="$data/runs/p3_campaign${number}_watch.log"
claim="$steps/watch_launched"
mkdir -p "$steps"

SEARCHED="### CHAIN DONE $name searched"
POLL_S=300
MAX_WAIT_S=345600   # 4 days: a queue of several campaigns, each of some hours

note() { echo "$(date -u +%FT%TZ) $*" >> "$log"; }

note "### WATCH START (code $GOLGE_WATCH_COMMIT, pid $(cat /proc/$$/winpid)); waiting for: $SEARCHED"
if [ -d "$claim" ]; then
    note "### WATCH END nothing started: the start was already claimed ($claim)"
    exit 0
fi

start=$(date +%s)
beat=0
while :; do
    # A marker line begins, after its time, with "### CHAIN"; a note of the
    # chain that only quotes one is not a marker.
    last=$(grep -a -E "^[^ ]+ ### CHAIN " "$chain" 2>/dev/null | tail -n 1)
    case "$last" in
        *"$SEARCHED") break ;;
        *"### CHAIN FAILED"*|*"### CHAIN DONE"*)
            note "### WATCH END nothing started: the chain ended with: $(echo "$last" | cut -d' ' -f3-)"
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
echo "$(date -u +%FT%TZ) claimed by the watcher of $GOLGE_WATCH_COMMIT; reports started from main at $head" > "$claim/claim.txt"
for script in p3_campaign1_first_look.py p3_campaign_triage.py; do
    if [ ! -f "$repo/scripts/$script" ]; then
        note "### WATCH END scripts/$script is not in the repository at $head"
        exit 1
    fi
done
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
cd "$repo" || exit 1
note "start: scripts/p3_campaign1_first_look.py $name from main at $head"
PYTHONPATH="$repo/src" "$repo/.venv/Scripts/python.exe" scripts/p3_campaign1_first_look.py "$name" \
    > "$steps/first_look.log" 2>&1
first=$?
note "first look exit $first; $(tail -n 1 "$steps/first_look.log" | cut -c1-200)"
if [ "$first" -ne 0 ]; then
    note "### WATCH END first look exit $first; the triage was not run"
    exit "$first"
fi
note "start: scripts/p3_campaign_triage.py $name"
PYTHONPATH="$repo/src" "$repo/.venv/Scripts/python.exe" scripts/p3_campaign_triage.py "$name" \
    > "$steps/triage.log" 2>&1
triage=$?
note "### WATCH END first look exit $first, triage exit $triage; $(tail -n 1 "$steps/triage.log" | cut -c1-200)"
exit "$triage"
