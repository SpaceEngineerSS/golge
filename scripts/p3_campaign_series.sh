#!/bin/bash
# Run several campaigns of the queue one after another in the foreground,
# each with its own chain, first look and triage
# (scripts/p3_campaign_foreground.sh for each). For one long unattended run
# from a notebook cell (notebooks/tike_run.ipynb).
#
#   - A campaign that fails is written into the series log and the next one
#     is started: one bad field does not hold back the others.
#   - Run again (the same list), the series skips the campaigns that are
#     finished (searched, reports written) and continues the first that is
#     not: its done steps are skipped and its running step resumes.
#   - One code version: the first run of a list records the code's commit;
#     a later run of the same list with another commit is refused, unless
#     GOLGE_SERIES_NEW_CODE=1 is given (the change is then written into the
#     log). Another list starts a new record.
#   - Interrupted (the cell was stopped), the campaign that runs is stopped
#     and no further one is started.
#
# Nothing here imitates activity: the output is that of the campaigns'
# runners, and one line of this script before and after each campaign.
#
#   - After a campaign's triage its second look is written
#     (scripts/p3_second_look.py; docs/reports/p3-second-look.md), then its
#     eclipsing-binary candidates (scripts/p3_eb_candidates.py;
#     docs/reports/p3-eb-candidates.md). A failure there is written into the
#     series log and stops nothing.
#
# usage: bash scripts/p3_campaign_series.sh <N> [<N>...]     (also "7-11")
#        bash scripts/p3_campaign_series.sh --unfinished <N> [<N>...]
#            prints the campaigns of the list that are not finished, and
#            runs nothing (the notebook's prompt offers the next batch of them)
# Log: <data>/runs/p3_campaign_series.log; the record of the list and its
# code: <data>/runs/p3_campaign_series.record
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
runs="$data/runs"
log="$runs/p3_campaign_series.log"
record="$runs/p3_campaign_series.record"
mkdir -p "$runs"

only_list=0
if [ "${1:-}" = "--unfinished" ]; then only_list=1; shift; fi
list=""
for word in "$@"; do
    case "$word" in
        *[!0-9-]* | '' | -* | *- | *-*-*) echo "usage: $0 <N> [<N>...] (numbers or a range such as 7-11)" >&2; exit 2 ;;
        *-*)
            first=${word%-*}; last=${word#*-}
            if [ "$first" -gt "$last" ]; then echo "usage: $0: the range $word runs backwards" >&2; exit 2; fi
            n=$first
            while [ "$n" -le "$last" ]; do list="$list $n"; n=$((n + 1)); done ;;
        *) list="$list $word" ;;
    esac
done
list=$(echo $list)
if [ -z "$list" ]; then echo "usage: $0 <N> [<N>...] (numbers or a range such as 7-11)" >&2; exit 2; fi

say() {
    local line; line="$(date -u +%FT%TZ) $*"
    echo "$line" >> "$log"
    echo "$line"
}

last_chain() { grep -a -E "^[^ ]+ ### CHAIN " "$runs/p3_campaign${1}_chain.log" 2>/dev/null | tail -n 1 | cut -d' ' -f2- | cut -c1-160; }
finished() {
    last_chain "$1" | grep -q "### CHAIN DONE campaign-$1 searched" && [ -f "$runs/p3_campaign${1}_chain/watch_launched/done" ]
}
if [ "$only_list" -eq 1 ]; then
    open=""
    for number in $list; do finished "$number" || open="$open $number"; done
    echo $open
    exit 0
fi

commit=$(golge_commit "$repo") || exit 2
if [ -f "$record" ] && [ "$(sed -n 's/^campaigns=//p' "$record")" = "$list" ]; then
    recorded=$(sed -n 's/^commit=//p' "$record")
    if [ "$recorded" != "$commit" ]; then
        if [ "${GOLGE_SERIES_NEW_CODE:-}" != "1" ]; then
            say "### SERIES REFUSED campaigns $list were started with code $recorded; the code here is $commit. One series, one code version: install $recorded again, or give GOLGE_SERIES_NEW_CODE=1 to go on with $commit"
            exit 3
        fi
        say "the code changes inside the series, allowed by the operator (GOLGE_SERIES_NEW_CODE=1): $recorded -> $commit"
        printf 'campaigns=%s\ncommit=%s\nstarted_utc=%s\n' "$list" "$commit" "$(date -u +%FT%TZ)" > "$record.partial" && mv "$record.partial" "$record"
    fi
else
    printf 'campaigns=%s\ncommit=%s\nstarted_utc=%s\n' "$list" "$commit" "$(date -u +%FT%TZ)" > "$record.partial" && mv "$record.partial" "$record"
fi

# second_look <N>: write the campaign's second look unless one is written
# (under any code version). Its own failure is logged and nothing else.
second_look() {
    local number=$1 out rc
    if ls "$data/previews/campaign-$number"@*/second_look/second_look.json > /dev/null 2>&1; then
        return 0
    fi
    out=$(
        export GOLGE_DATA_DIR GOLGE_PREVIEW_TAG="$commit" PYTHONPATH
        GOLGE_DATA_DIR=$(golge_native "$data")
        PYTHONPATH=$(golge_native "$repo/src")
        export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
        cd "$repo" && "$(golge_python "${GOLGE_VENV:-$repo/.venv}")" scripts/p3_second_look.py "campaign-$number" 2>&1
    )
    rc=$?
    if [ "$rc" -eq 0 ]; then
        say "$(echo "$out" | tail -n 1 | cut -c1-300)"
    else
        say "campaign-$number: second look NOT WRITTEN (exit $rc): $(echo "$out" | tail -n 1 | cut -c1-200); the series goes on (later: bash scripts/p3_second_look.sh $number)"
    fi
}

# eb_candidates <N>: write the campaign's eclipsing-binary candidates
# (scripts/p3_eb_candidates.py; docs/reports/p3-eb-candidates.md) unless they
# are written (under any code version), after its second look. Its own
# failure is logged and nothing else.
eb_candidates() {
    local number=$1 out rc
    if ls "$data/previews/campaign-$number"@*/eb_candidates/eb_candidates.json > /dev/null 2>&1; then
        return 0
    fi
    out=$(
        export GOLGE_DATA_DIR GOLGE_PREVIEW_TAG="$commit" PYTHONPATH
        GOLGE_DATA_DIR=$(golge_native "$data")
        PYTHONPATH=$(golge_native "$repo/src")
        export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
        cd "$repo" && "$(golge_python "${GOLGE_VENV:-$repo/.venv}")" scripts/p3_eb_candidates.py "campaign-$number" 2>&1
    )
    rc=$?
    if [ "$rc" -eq 0 ]; then
        say "$(echo "$out" | tail -n 1 | cut -c1-300)"
    else
        say "campaign-$number: eclipsing-binary candidates NOT WRITTEN (exit $rc): $(echo "$out" | tail -n 1 | cut -c1-200); the series goes on (later: bash scripts/p3_eb_candidates.sh $number)"
    fi
}

child=""
stop() {
    if [ -n "$child" ]; then
        kill -TERM "$child" 2> /dev/null
        wait "$child" 2> /dev/null
    fi
    say "### SERIES INTERRUPTED campaigns $list; nothing further is started; run again to continue"
    exit 130
}
trap stop INT TERM

say "### SERIES START campaigns $list (code $commit, $(golge_branch "$repo"); free disk $(df -h "$data" | awk 'NR==2 {print $4}'))"
ok=0; bad=0; skipped=0
for number in $list; do
    if finished "$number"; then
        say "campaign-$number: finished earlier, skipped"
        skipped=$((skipped + 1))
        second_look "$number"
        eb_candidates "$number"
        continue
    fi
    say "campaign-$number: starting"
    bash "$repo/scripts/p3_campaign_foreground.sh" "$number" &
    child=$!
    wait "$child"
    rc=$?
    child=""
    if finished "$number"; then
        say "campaign-$number: finished (searched, reports written)"
        ok=$((ok + 1))
        second_look "$number"
        eb_candidates "$number"
    else
        watch_last=$(grep -a -E '^[^ ]+ ### WATCH ' "$runs/p3_campaign${number}_watch.log" 2> /dev/null | tail -n 1 | cut -d' ' -f2- | cut -c1-120)
        say "campaign-$number: NOT FINISHED (runner exit $rc; chain: $(last_chain "$number"); watcher: ${watch_last:-not run}); going on with the next"
        bad=$((bad + 1))
    fi
done
say "### SERIES END campaigns $list: $ok finished now, $skipped finished earlier, $bad not finished"
GOLGE_STATUS_SIZES=${GOLGE_STATUS_SIZES:-campaigns} bash "$repo/scripts/p3_campaign_status.sh" $list
[ "$bad" -eq 0 ]
