#!/bin/bash
# Run a campaign of the queue in the foreground: the chain, then its
# watcher, as children of the caller, with their logs copied to standard
# output as they are written. For a host that stops a server whose only
# activity is a detached process (a JupyterHub: TIKE stopped a detached job
# about 30 minutes after the last browser activity, 2026-12-09): started
# from a notebook cell (notebooks/tike_run.ipynb), the kernel is busy with
# this work for as long as the campaign runs.
#
# Nothing here imitates activity: the output is the chain's own log, the
# step logs and the watcher's log, line by line as the steps write them,
# and nothing else; a step that writes nothing for an hour prints nothing
# for an hour. Whether the host keeps a server with a busy kernel is the
# host's rule. If the server is stopped all the same, running this again
# (or scripts/p3_campaign_continue.sh) continues the campaign: done steps
# are skipped and each step resumes from its own records.
#
# usage: bash scripts/p3_campaign_foreground.sh <N>
# The queue rules hold as for any chain: with [queue] enabled = false the
# chain runs nothing unless GOLGE_QUEUE_ENABLED=1 is given (the notebook
# cell gives it: running the cell is the operator's start).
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
steps="$runs/p3_campaign${number}_chain"
chain_log="$runs/p3_campaign${number}_chain.log"
watch_log="$runs/p3_campaign${number}_watch.log"
mkdir -p "$steps"
touch "$chain_log" "$watch_log"
cd "$repo" || exit 1

running() { golge_processes "p3_campaign_$1\.sh $number( |\"|'|\$)" | grep -c . ; }
last_chain() { grep -a -E "^[^ ]+ ### CHAIN " "$chain_log" 2>/dev/null | tail -n 1; }

# The logs, followed by name (a step log appears when its step starts).
follow=("$chain_log" "$watch_log" "$steps/c00_select.log" "$steps/c01_fetch.log" "$steps/c02_bases.attempt")
for round in 1 2 3 4 5 6 7 8 9 10 11 12; do follow+=("$steps/round_${round}_search.log"); done
# -q: the lines only, no file headers; --pid: the copy ends with this script.
tail -q -n 0 -F --pid=$$ "${follow[@]}" 2> /dev/null &
tail_pid=$!
child=""
stop() {
    # Interrupted (the cell was stopped): end the step that runs; the next
    # start resumes it. Only this script's own children are signalled.
    if [ -n "$child" ]; then
        kill -TERM -- "-$child" 2> /dev/null
        kill -TERM "$child" 2> /dev/null
        echo "interrupted: campaign-$number stopped; start again to continue"
    else
        echo "interrupted: nothing started here was running"
    fi
    kill "$tail_pid" 2> /dev/null
    exit 130
}
trap stop INT TERM

# The end lines ("### CHAIN DONE|FAILED", "### WATCH END") a log holds.
ends() {
    local n
    n=$(grep -a -c -E "^[^ ]+ ### (CHAIN (DONE|FAILED)|WATCH END)" "$1" 2>/dev/null)
    echo "${n:-0}"
}

# run_part <chain|watch>: run the script in the foreground. If one is
# running already (started detached earlier), wait for that one instead;
# if it goes away without writing its end line (it was killed), the script
# is run here, and resumes.
run_part() {
    local part=$1 log=$chain_log
    [ "$part" = "watch" ] && log=$watch_log
    if [ "$(running "$part")" -gt 0 ]; then
        local before; before=$(ends "$log")
        echo "campaign-$number: a $part is already running; following its log"
        while [ "$(running "$part")" -gt 0 ]; do sleep 30; done
        if [ "$(ends "$log")" -gt "$before" ]; then
            tail -n 1 "$log" | grep -q "### CHAIN FAILED" && return 1
            return 0
        fi
        echo "campaign-$number: that $part ended without its end line; running it here"
    fi
    if command -v setsid > /dev/null 2>&1; then
        setsid bash "scripts/p3_campaign_${part}.sh" "$number" < /dev/null &
    else
        bash "scripts/p3_campaign_${part}.sh" "$number" < /dev/null &
    fi
    child=$!
    wait "$child"
    local rc=$?
    child=""
    return "$rc"
}

echo "campaign-$number in the foreground: code $(golge_commit "$repo") ($(golge_branch "$repo")), data $data"
if last_chain | grep -q "### CHAIN DONE campaign-$number searched"; then
    echo "chain: finished earlier ($(last_chain | cut -c1-90))"
    chain_rc=0
else
    run_part chain
    chain_rc=$?
fi
if last_chain | grep -q "### CHAIN DONE campaign-$number searched"; then
    if [ -f "$steps/watch_launched/done" ]; then
        echo "watcher: its reports are written"
    else
        run_part watch
    fi
fi
sleep 2
kill "$tail_pid" 2> /dev/null
echo "campaign-$number: $(last_chain | cut -d' ' -f2- | cut -c1-200)"
watch_last=$(grep -a -E '^[^ ]+ ### WATCH ' "$watch_log" 2> /dev/null | tail -n 1 | cut -d' ' -f2- | cut -c1-200)
echo "watcher: ${watch_last:-not run}"
exit "$chain_rc"
