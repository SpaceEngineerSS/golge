#!/bin/bash
# One line per campaign: where it stands, from its logs and files only (it
# opens no manifest and no table, and changes nothing).
#
# Sizes: each campaign's line ends with the size of its tables and of its
# reports, and a last line gives the size of the whole data directory.
# Measuring reads every directory entry: seconds for a campaign, minutes for
# the whole data directory with its raw cache of tens of thousands of files
# (nine minutes and more on the development machine), which is why that
# line comes last. GOLGE_STATUS_SIZES=campaigns leaves the last line out,
# GOLGE_STATUS_SIZES=0 every size.
#
# usage: bash scripts/p3_campaign_status.sh [<N>...]
# Without numbers: the campaigns of the last series
# (<data>/runs/p3_campaign_series.record), or else every campaign that has a
# chain log. The details of one campaign: scripts/p3_campaign_progress.sh <N>.
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
runs="$data/runs"
list="$*"
if [ -z "$list" ] && [ -f "$runs/p3_campaign_series.record" ]; then
    list=$(sed -n 's/^campaigns=//p' "$runs/p3_campaign_series.record")
fi
if [ -z "$list" ]; then
    list=$(find "$runs" -maxdepth 1 -name 'p3_campaign*_chain.log' 2> /dev/null | sed 's|.*p3_campaign||; s|_chain\.log$||' | grep -E '^[0-9]+$' | sort -n | tr '\n' ' ')
fi
count() { find "$1" -maxdepth 1 -name "$2" 2> /dev/null | wc -l | tr -d ' '; }
alive=$(golge_processes "p3_campaign_(chain|watch)\.sh [0-9]+")

sizes=${GOLGE_STATUS_SIZES:-1}
# gib <path>...: the size of the paths that exist, together, in GiB.
gib() {
    local have=() path
    for path in "$@"; do [ -e "$path" ] && have+=("$path"); done
    if [ "${#have[@]}" -eq 0 ]; then echo "0.00 GiB"; return; fi
    du -sk "${have[@]}" 2> /dev/null | awk '{s += $1} END {printf "%.2f GiB", s / 1048576}'
}
echo "$(date -u +%FT%TZ)  free disk $(df -h "$data" | awk 'NR==2 {print $4}')  (label: exploratory, validation incomplete)"
for number in $list; do
    case "$number" in *[!0-9]* | '') echo "usage: $0 [<campaign number>...]" >&2; exit 2 ;; esac
    steps="$runs/p3_campaign${number}_chain"
    main="$runs/p3_campaign${number}_chain.log"
    root="$data/campaigns/campaign-$number"
    if [ ! -f "$main" ]; then
        printf 'campaign-%-3s not begun\n' "$number"
        continue
    fi
    last=$(grep -a -E "^[^ ]+ ### CHAIN " "$main" | tail -n 1)
    done_steps=$(find "$steps" -maxdepth 1 -name '*.done' 2> /dev/null | sed 's|.*/||; s|\.done$||; s|^c0[0-9]_||' | sort | tr '\n' ',' | sed 's/,$//')
    if echo "$alive" | grep -q -E "p3_campaign_(chain|watch)\.sh $number( |\"|'|\$)"; then
        state="RUNNING"
        step=$(grep -a -E "^[^ ]+ (start|round) " "$main" | tail -n 1 | cut -d' ' -f2-3 | tr -d ':')
        [ -n "$step" ] && state="RUNNING ($step)"
    elif echo "$last" | grep -q "### CHAIN DONE campaign-$number searched"; then
        if [ -f "$steps/watch_launched/done" ]; then state="FINISHED"; else state="SEARCHED, watcher not finished"; fi
    elif echo "$last" | grep -q "### CHAIN FAILED"; then
        state="FAILED $(echo "$last" | sed 's/.*### CHAIN FAILED //' | cut -c1-50)"
    elif echo "$last" | grep -q "### CHAIN DONE"; then
        state="NOT RUN ($(echo "$last" | sed 's/.*### CHAIN DONE //' | cut -c1-70))"
    else
        state="STOPPED (no end line; run again to continue)"
    fi
    started=$(grep -a -m 1 -E "^[^ ]+ ### CHAIN START" "$main" | cut -d' ' -f1)
    survivors=""
    summary="$data/previews/campaign-$number/triage/triage.md"
    [ -f "$summary" ] && survivors="  reports: previews/campaign-$number"
    if [ "$sizes" != "0" ]; then
        survivors="$survivors  size: tables $(gib "$root"), reports $(gib "$data/previews/campaign-$number" "$data/previews/campaign-$number"@*)"
    fi
    printf 'campaign-%-3s %s  steps done: %s  stars fetched %s, searched %s, rounds %s  began %s  last line %s%s\n' \
        "$number" "$state" "${done_steps:-none}" \
        "$(count "$root/lightcurves" 'tic*_segments.parquet')" \
        "$(count "$root/search/observed" 'tic*_summary.json')" \
        "$(count "$steps" 'round_*_search.log')" \
        "${started:-?}" "$(tail -n 1 "$main" | cut -d' ' -f1)" "$survivors"
done
if [ "$sizes" != "0" ] && [ "$sizes" != "campaigns" ]; then
    echo "data directory $data: $(gib "$data") in all (campaigns $(gib "$data/campaigns"), reports $(gib "$data/previews"), raw cache $(gib "$data/cache"))"
fi
