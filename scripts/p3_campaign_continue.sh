#!/bin/bash
# One command to start a campaign of the queue or to continue it from
# wherever it stopped: after a stop of the chain, a failure, or a restart of
# the machine or server it ran on. It starts, detached, whatever of the
# campaign's chain and watcher is neither running nor finished, and nothing
# else. Safe to run at any time: with both running, or with the campaign
# finished, it starts nothing and says so.
#
# usage: bash scripts/p3_campaign_continue.sh <N>
#
# The chain itself decides what work is left (scripts/lib_chain.sh: done
# steps are skipped; each step continues from its own records). The queue
# rules stay in force: with [queue] enabled = false in
# configs/exploratory.toml the chain runs no step unless this command is
# given GOLGE_QUEUE_ENABLED=1, which is the operator's explicit start.
set -u
case "${1:-}" in
    '' | *[!0-9]*) echo "usage: $0 <campaign number>" >&2; exit 2 ;;
esac
number=$1
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
runs="$data/runs"
chain_log="$runs/p3_campaign${number}_chain.log"
watch_log="$runs/p3_campaign${number}_watch.log"
mkdir -p "$runs"

last_marker() { grep -a -E "^[^ ]+ ### $1 " "$2" 2>/dev/null | tail -n 1; }
running() { golge_processes "p3_campaign_$1\.sh $number( |\"|'|\$)" | grep -c . ; }

# Settings a detached process must be given in its command where the
# launcher does not pass the environment on (Windows).
settings=""
for name in GOLGE_DATA_DIR GOLGE_VENV GOLGE_ENV_FILE GOLGE_CHAIN_NIGHT GOLGE_QUEUE_ENABLED \
    GOLGE_QUEUE_STANDALONE GOLGE_SINGLE_SESSION GOLGE_ALLOW_BRANCH; do
    value=$(eval "printf '%s' \"\${$name:-}\"")
    [ -n "$value" ] && settings="$settings$name='$value' "
done

echo "campaign-$number: code $(golge_commit "$repo") ($(golge_branch "$repo")), data $data"
if [ "$(running chain)" -gt 0 ]; then
    echo "chain: running; not started again"
elif last_marker CHAIN "$chain_log" | grep -q "### CHAIN DONE campaign-$number searched"; then
    echo "chain: finished ($(last_marker CHAIN "$chain_log" | cut -c1-80)); not started again"
else
    starts() { local n; n=$(grep -a -c "### CHAIN START" "$chain_log" 2>/dev/null); echo "${n:-0}"; }
    before=$(starts)
    echo "chain: starting (last line: $(tail -n 1 "$chain_log" 2>/dev/null | cut -c1-100))"
    golge_detach "$repo" "${settings}bash scripts/p3_campaign_chain.sh $number"
    # Wait for the chain's own start line, so the watcher reads the new run.
    waited=0
    until [ "$(starts)" -gt "$before" ] || [ "$waited" -ge 180 ]; do
        sleep 3
        waited=$((waited + 3))
    done
    echo "chain: $(last_marker CHAIN "$chain_log" | cut -c1-160)"
fi

if [ "$(running watch)" -gt 0 ]; then
    echo "watcher: running; not started again"
elif [ -f "$runs/p3_campaign${number}_chain/watch_launched/done" ]; then
    echo "watcher: its reports are written; not started again"
elif last_marker CHAIN "$chain_log" | grep -q "### CHAIN DONE campaign-$number not "; then
    echo "watcher: not started (the chain ran nothing: $(last_marker CHAIN "$chain_log" | cut -d' ' -f3- | cut -c1-120))"
else
    echo "watcher: starting"
    golge_detach "$repo" "${settings}bash scripts/p3_campaign_watch.sh $number"
fi
echo "progress: bash scripts/p3_campaign_progress.sh $number"
