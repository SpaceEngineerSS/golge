#!/bin/bash
# Show where a campaign of the queue stands, from its logs and files only
# (it opens no manifest and changes nothing).
#
# usage: bash scripts/p3_campaign_progress.sh <N>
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
root="$data/campaigns/campaign-$number"
count() { find "$1" -maxdepth 1 -name "$2" 2>/dev/null | wc -l | tr -d ' '; }

echo "campaign-$number at $(date -u +%FT%TZ) (label: exploratory, validation incomplete)"
echo "--- processes"
golge_processes "p3_campaign_(chain|watch)\.sh $number( |\"|'|\$)" | cut -c1-140
echo "--- chain log, last lines ($runs/p3_campaign${number}_chain.log)"
tail -n 8 "$runs/p3_campaign${number}_chain.log" 2>/dev/null | cut -c1-200
echo "--- steps done: $(find "$steps" -maxdepth 1 -name '*.done' 2>/dev/null | sed 's|.*/||; s|\.done$||' | sort | tr '\n' ' ')"
if [ -f "$steps/c01_fetch.log" ]; then
    echo "--- fetch: $(grep -a -c '^batch of' "$steps/c01_fetch.log") batches reported; stars with tables: $(count "$root/lightcurves" 'tic*_segments.parquet')"
fi
for log in "$steps/c02_bases.attempt" "$steps/c02_bases.log"; do
    if [ -s "$log" ]; then
        echo "--- bases ($(basename "$log")): $(grep -a -E -c '^[0-9]+/[0-9]+ ' "$log") CCD-sectors decided in this attempt; last:"
        grep -a -E '^[0-9]+/[0-9]+ ' "$log" | tail -n 2 | cut -c1-160
        break
    fi
done
if [ -d "$root/search/observed" ]; then
    echo "--- search: $(count "$root/search/observed" 'tic*_summary.json') stars searched; rounds: $(count "$steps" 'round_*_search.log')"
fi
echo "--- watcher log, last lines"
tail -n 3 "$runs/p3_campaign${number}_watch.log" 2>/dev/null | cut -c1-200
[ -d "$data/previews/campaign-$number" ] && echo "--- reports: $data/previews/campaign-$number"
echo "--- disk of the data directory"
df -h "$data" | tail -n 1
if [ -r /sys/fs/cgroup/memory.max ]; then
    echo "--- memory of the container: limit $(cat /sys/fs/cgroup/memory.max), in use $(cat /sys/fs/cgroup/memory.current 2>/dev/null) bytes"
fi
