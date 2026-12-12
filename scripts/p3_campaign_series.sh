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
# usage: bash scripts/p3_campaign_series.sh <N> [<N>...]     (also "7-11")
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

last_chain() { grep -a -E "^[^ ]+ ### CHAIN " "$runs/p3_campaign${1}_chain.log" 2>/dev/null | tail -n 1 | cut -d' ' -f2- | cut -c1-160; }
finished() {
    last_chain "$1" | grep -q "### CHAIN DONE campaign-$1 searched" && [ -f "$runs/p3_campaign${1}_chain/watch_launched/done" ]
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
    else
        watch_last=$(grep -a -E '^[^ ]+ ### WATCH ' "$runs/p3_campaign${number}_watch.log" 2> /dev/null | tail -n 1 | cut -d' ' -f2- | cut -c1-120)
        say "campaign-$number: NOT FINISHED (runner exit $rc; chain: $(last_chain "$number"); watcher: ${watch_last:-not run}); going on with the next"
        bad=$((bad + 1))
    fi
done
say "### SERIES END campaigns $list: $ok finished now, $skipped finished earlier, $bad not finished"
bash "$repo/scripts/p3_campaign_status.sh" $list
[ "$bad" -eq 0 ]
