#!/bin/bash
# One exploratory campaign of the queue (configs/exploratory.toml
# [fields.campaign-N], [queue]; operator instruction of 2026-12-06): the
# target draw, the fetch through the indexed path, the missing bases, the
# search; the same steps and rules as campaign 2
# (scripts/p3_campaign2_chain.sh). Every output is exploratory
# ("exploratory, validation incomplete"): nothing is fitted, evaluated or
# exported here. Day mode (2 workers) unless GOLGE_CHAIN_NIGHT=1.
#
# The same script runs on the development machine (Windows, Git Bash) and on
# a Linux host: what differs is in scripts/lib_platform.sh (data directory,
# interpreter, priority, frozen copy with or without a git checkout), and a
# machine's settings come from its environment file (read there).
#
# Campaigns run one after another, each with its own chain, logs and locks:
#   - campaign N waits for the last "### CHAIN DONE|FAILED" line of campaign
#     N-1's chain, then (when that campaign was searched) for the end of its
#     watcher, which writes the reports, at most WATCH_WAIT_S;
#   - a campaign that has not begun does not start after [queue]
#     start_deadline_utc, nor with less free disk than [queue]
#     min_free_disk_gb; the chain then ends with
#     "### CHAIN DONE campaign-N not started (...)", which also holds back
#     the campaigns queued behind it (each makes the same test);
#   - a campaign that has begun (its c00_select.log exists) is resumed by a
#     rerun whatever the hour;
#   - with [queue] enabled = false no chain runs any step: it ends with
#     "### CHAIN DONE campaign-N not run (the queue is disabled ...)", unless
#     the operator starts it with GOLGE_QUEUE_ENABLED=1 (an explicit start,
#     written into the log);
#   - GOLGE_QUEUE_STANDALONE=1 (a machine that runs campaigns on their own):
#     no wait for campaign N-1 and no start deadline; the free-disk rule
#     stays.
#
# Start or continue a campaign with scripts/p3_campaign_continue.sh <N>.
#
# usage: scripts/p3_campaign_chain.sh <N>   (rerun after any stop: done steps are skipped)
#        GOLGE_CHAIN_NIGHT=1 scripts/p3_campaign_chain.sh <N>
#
# Logs (data = GOLGE_DATA_DIR; on Windows, when unset, %LOCALAPPDATA%\golge\Cache):
#   <data>/runs/p3_campaign<N>_chain.log          one line per step, then "### CHAIN DONE" or "FAILED"
#   <data>/runs/p3_campaign<N>_chain/<step>.log   the full output of each step
#   <data>/runs/p3_campaign<N>_chain/<step>.done  marker holding the exit code
set -u
case "${1:-}" in
    ''|*[!0-9]*) echo "usage: $0 <campaign number>" >&2; exit 2 ;;
esac
number=$1
# Frozen code: the chain runs from a copy of the commit it was started at
# (<data>/code/<commit>, from git archive), so later edits to the working
# tree never reach a running step. The main environment's Python imports
# golge from that copy (PYTHONPATH precedes the editable install). Code
# unpacked from an archive has no git checkout: the copy is then made from
# the unpacked files and named by the archive's commit file
# (scripts/lib_platform.sh, golge_freeze).
. "$(cd "$(dirname "$0")" && pwd)/lib_platform.sh"
golge_load_env
if [ -z "${GOLGE_FROZEN:-}" ]; then
    repo=$(cd "$(dirname "$0")/.." && pwd)
    data=$(golge_data_dir) || exit 2
    snap=$(golge_freeze "$repo" "$data") || exit 2
    git_dir=""
    [ -d "$repo/.git" ] && git_dir="$repo/.git"
    GOLGE_FROZEN=1 GOLGE_VENV="${GOLGE_VENV:-$repo/.venv}" GOLGE_GIT_DIR="$git_dir" \
        exec bash "$snap/scripts/$(basename "$0")" "$number"
fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset GOLGE_NIGHT_MODE GOLGE_WORKER_PEAK_GB
[ "${GOLGE_CHAIN_NIGHT:-}" = "1" ] && export GOLGE_NIGHT_MODE=1
golge_idle
repo=$(cd "$(dirname "$0")/.." && pwd)
data=$(golge_data_dir) || exit 2
python=$(golge_python "$GOLGE_VENV")
name="campaign-$number"
previous=$((number - 1))
runs="$data/runs"
steps="$runs/p3_campaign${number}_chain"
main="$runs/p3_campaign${number}_chain.log"
campaigns="$data/campaigns"
mkdir -p "$steps"
cd "$repo" || exit 1

# note, finish, network_failure and run (the step runner, with its markers).
. "$repo/scripts/lib_chain.sh"

# Move run.lock files of dead runs aside (the lock module never removes
# them). Which lock is stale, and why, is decided by golge.campaign.lock
# (a dead process of this host; an earlier session of this host; or, where
# GOLGE_SINGLE_SESSION=1 is declared, an earlier session on another host
# name); the reason is written into the log with every lock moved.
clear_stale() {
    local lock
    while IFS= read -r lock; do
        local verdict state reason
        verdict=$(py -c "
import json, sys
from pathlib import Path
from golge.campaign.lock import lock_reason
print('|'.join(lock_reason(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))))
" "$(golge_native "$lock")" 2>/dev/null)
        state=${verdict%%|*}
        reason=${verdict#*|}
        if [ "$state" = "stale" ]; then
            local dir; dir=$(dirname "$lock")
            mkdir -p "$dir/stages/stale_locks"
            mv "$lock" "$dir/stages/stale_locks/run.lock.$(date -u +%Y%m%dT%H%M%SZ)"
            note "stale lock moved aside: $lock ($reason)"
        elif [ "$state" = "foreign" ]; then
            note "lock left in place: $lock ($reason)"
        fi
    done < <(find "$campaigns" -maxdepth 3 -name run.lock 2>/dev/null)
}

golge() {
    PYTHONPATH="$repo/src" "$python" -c \
        "import sys; from golge.cli import app; sys.argv[0] = 'golge'; app()" --log-level WARNING "$@"
}
py() { PYTHONPATH="$repo/src" "$python" "$@"; }
win() { golge_native "$1"; }

# complete: 0 when every selected star is ready and has a search summary.
complete() {
    py -c "
import sys
from pathlib import Path
import pandas as pd
root = Path(sys.argv[1])
status = root / 'search_status.parquet'
if not status.is_file():
    sys.exit(1)
states = pd.read_parquet(status)
selection = pd.read_parquet(root / 'selection.parquet')
wanted = {int(t) for t in selection.loc[selection['selected'], 'tic_id']}
# Stars whose files stayed short or unreadable (explore-fetch) are out.
failed = root / 'fetch_failed.parquet'
if failed.is_file():
    wanted -= {int(t) for t in pd.read_parquet(failed)['tic_id']}
if {int(t) for t in states['tic_id']} != wanted:
    sys.exit(1)
done = all((root / 'search' / 'observed' / f'tic{t}_summary.json').is_file() for t in wanted)
sys.exit(0 if done and (states['state'] == 'ready').all() else 1)
" "$(win "$campaigns/$name")"
}

# bases: explore-bases, then the check for an empty answer of the TIC query of
# the field (scripts/p3_campaign_bases_check.py; 2026-12-06: campaign 3 got
# one, every CCD-sector was recorded without a basis and the search ran on
# that). After an empty answer the decisions of the attempt are moved aside
# and the step fails as a network failure, which `run` retries.
bases() {
    local since rc
    since=$(date +%s)
    golge explore-bases > "$steps/c02_bases.attempt" 2>&1
    rc=$?
    cat "$steps/c02_bases.attempt"
    py scripts/p3_campaign_bases_check.py "$name" "$since" "$(win "$steps/c02_bases.attempt")" || return $?
    return "$rc"
}

# Search rounds allowed before the chain stops (a round reruns only failed
# or unsearched stars), ROUND_WAIT_S apart.
MAX_ROUNDS=6
ROUND_WAIT_S=600
# Longest wait for the previous campaign's watcher (its two reports take
# minutes; an hour covers a slow machine).
WATCH_WAIT_S=3600

export GOLGE_GIT_DIR
export GOLGE_CAMPAIGN=$name
where=$(py -c "import golge; print(golge.__file__)")
note "### CHAIN START ${name^^} (${GOLGE_NIGHT_MODE:+night mode, }code $(basename "$repo"), golge from $where, free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
if ! py scripts/p3_confirm_preflight.py > "$steps/preflight.log" 2>&1; then
    note "FAILED preflight:"
    tail -n 20 "$steps/preflight.log" >> "$main"
    finish FAILED "at preflight (configuration keys missing; no step run)" 1
fi
note "$(tail -n 1 "$steps/preflight.log")"

# The queue rules ([queue]): the start deadline as epoch seconds and its
# text, the least free disk in GiB, and whether the campaign has a field.
rules=$(py -c "
import datetime, sys
from golge.config import load_config
cfg = load_config('exploratory')
queue = cfg['queue']
when = datetime.datetime.fromisoformat(str(queue['start_deadline_utc']).replace('Z', '+00:00'))
print(int(when.timestamp()), queue['start_deadline_utc'], int(queue['min_free_disk_gb']), int(sys.argv[1] in cfg['fields']), int(bool(queue.get('enabled', True))))
" "$name") || finish FAILED "at the queue rules ([queue] of configs/exploratory.toml)" 1
read -r deadline deadline_text min_free has_field enabled <<< "$rules"
if [ "$enabled" != "1" ] && [ "${GOLGE_QUEUE_ENABLED:-}" = "1" ]; then
    note "the queue is disabled in the configuration; started all the same by the operator (GOLGE_QUEUE_ENABLED=1)"
    enabled=1
fi
standalone=${GOLGE_QUEUE_STANDALONE:-0}

# A disabled queue runs nothing, not even a campaign that has begun
# (operator pause of 2026-12-06). The line is no "searched" line, so no
# watcher writes a report after it.
if [ "$enabled" != "1" ]; then
    finish DONE "$name not run (the queue is disabled: [queue] enabled = false in configs/exploratory.toml)" 0
fi

# may_start: return when the campaign may run; otherwise end the chain.
may_start() {
    [ -e "$steps/c00_select.log" ] && return 0
    if [ "$has_field" != "1" ]; then
        finish DONE "$name not started (no [fields.$name] in configs/exploratory.toml)" 0
    fi
    if [ "$standalone" != "1" ] && [ "$(date +%s)" -ge "$deadline" ]; then
        finish DONE "$name not started (after the start deadline $deadline_text)" 0
    fi
    local free
    free=$(df -k "$data" | awk 'NR==2 {print int($4 / 1048576)}')
    if [ "$free" -lt "$min_free" ]; then
        finish DONE "$name not started (free disk $free GiB, below $min_free GiB)" 0
    fi
    return 0
}

# The last marker line of the previous chain: a line that begins, after its
# time, with "### CHAIN". A note that only quotes such a line is not one
# (2026-12-06: this chain's own note "campaign 2 ended: ... ### CHAIN DONE"
# was read as the end of campaign 3 and started campaigns 4 and 5 at once).
previous_last() {
    grep -a -E "^[^ ]+ ### CHAIN " "$runs/p3_campaign${previous}_chain.log" 2>/dev/null | tail -n 1
}

# previous_reported: 0 when the last marker line of the previous watcher is
# its end (an earlier run of that watcher may have ended before a restart).
previous_reported() {
    grep -a -E "^[^ ]+ ### WATCH " "$runs/p3_campaign${previous}_watch.log" 2>/dev/null | tail -n 1         | grep -q "### WATCH END"
}

waited=0
if [ "$standalone" = "1" ]; then
    note "standalone (GOLGE_QUEUE_STANDALONE=1): no wait for campaign $previous, no start deadline"
else
    until previous_last | grep -q "### CHAIN \(DONE\|FAILED\)"; do
        may_start
        [ $((waited % 3600)) -eq 0 ] && note "waiting for campaign $previous (its chain)"
        sleep 60
        waited=$((waited + 60))
    done
    note "campaign $previous ended: $(previous_last | cut -d' ' -f3- | cut -c1-160)"
fi
if [ "$standalone" != "1" ] && previous_last | grep -q "### CHAIN DONE campaign-$previous searched"; then
    waited=0
    until previous_reported; do
        if [ "$waited" -ge "$WATCH_WAIT_S" ]; then
            note "campaign $previous: no end of its watcher after ${waited}s; going on"
            break
        fi
        [ "$waited" -eq 0 ] && note "waiting for campaign $previous (its reports)"
        sleep 60
        waited=$((waited + 60))
    done
fi
may_start

run c00_select 0 golge explore-select
note "$(tail -n 1 "$steps/c00_select.log" | cut -c1-400)"
run c01_fetch 0 golge explore-fetch
note "$(tail -n 1 "$steps/c01_fetch.log")"
run c02_bases 0 bases
note "$(grep -a 'addendum' "$steps/c02_bases.log" | tail -n 1 | cut -c1-300)"

round=$(find "$steps" -name "round_*_search.log" | wc -l)
until complete; do
    if [ "$round" -ge "$MAX_ROUNDS" ]; then
        finish FAILED "$name not fully searched after $round rounds" 1
    fi
    [ "$round" -gt 0 ] && sleep "$ROUND_WAIT_S"
    round=$((round + 1))
    clear_stale
    start=$(date +%s)
    golge explore-search > "$steps/round_${round}_search.log" 2>&1
    rc=$?
    note "round $round explore-search: exit $rc, $(( $(date +%s) - start ))s; $(grep -E '^stars:' "$steps/round_${round}_search.log" | tail -n 1)"
done
finish DONE "$name searched" 0
