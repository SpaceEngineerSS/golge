#!/bin/bash
# Pack the small files of campaigns 4 to 6, the second look of every campaign,
# the vetting and follow-up of triage survivors and the files of the
# platform-equivalence check that the development machine does not have,
# into one archive in the
# home directory, for one download. Reads only; changes nothing in the data
# directory. A file that does not exist is left out and named.
#
# usage: bash scripts/tike_pack_back.sh [output archive]
#        (default: ~/golge-geri.tar.gz)
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
out=${1:-$HOME/golge-geri.tar.gz}
list=$(mktemp)
cd "$data" || exit 1
{
    # The triage of campaigns 4 to 6: the first reports' tables, and the
    # whole triage folder of every re-triage (tables, summaries, survivors).
    find previews -maxdepth 3 -path 'previews/campaign-[456]/triage/triage_tces.csv' 2> /dev/null
    find previews -maxdepth 3 -path 'previews/campaign-[456]/triage/triage.json' 2> /dev/null
    find previews -maxdepth 2 -path 'previews/campaign-[456]@*/triage' -type d 2> /dev/null
    # The second look of every campaign (tables, summaries, figures) and the
    # triage summaries of the campaigns of the series.
    find previews -maxdepth 2 -path 'previews/campaign-*@*/second_look' -type d 2> /dev/null
    find previews -maxdepth 3 -path 'previews/campaign-*/triage/triage.json' 2> /dev/null
    find previews -maxdepth 3 -path 'previews/campaign-*/triage/triage.md' 2> /dev/null
    find runs -maxdepth 1 -name 'p3_second_look.log' 2> /dev/null
    # The eclipsing-binary candidates of every campaign (tables, VSX cone, figures).
    find previews -maxdepth 2 -path 'previews/campaign-*@*/eb_candidates' -type d 2> /dev/null
    find runs -maxdepth 1 -name 'p3_eb_candidates.log' 2> /dev/null
    # The vetting of triage survivors (pages, tables, figures; not the light curves).
    find previews -maxdepth 2 -path 'previews/vetting@*/*' -type d -prune 2> /dev/null | while read -r star; do
        find "$star" -path "$star/lightcurves" -prune -o -type f -print
    done
    find runs -maxdepth 1 -name 'p3_vetting.log' 2> /dev/null
    # The follow-up of a vetted event (pages, tables, figures, archive replies; not the light curves).
    find previews -maxdepth 2 -path 'previews/followup@*/*' -type d -prune 2> /dev/null | while read -r star; do
        find "$star" -path "$star/lightcurves" -prune -o -type f -print
    done
    find runs -maxdepth 1 -name 'p3_followup.log' 2> /dev/null
    # What each fetch step spent on downloads and on writing tables.
    find campaigns -maxdepth 2 -path 'campaigns/campaign-*/fetch_log.parquet' 2> /dev/null
    # The first platform comparison: its report and two tables of each star.
    find campaigns -maxdepth 2 -path 'campaigns/equivalence*/equivalence_report.*' 2> /dev/null
    find campaigns -maxdepth 4 -path 'campaigns/equivalence*/search/observed/tic*_detections.parquet' 2> /dev/null
    find campaigns -maxdepth 4 -path 'campaigns/equivalence*/search/observed/tic*_periodic.parquet' 2> /dev/null
    # The basis decisions made here (summaries only, not the bases).
    find campaigns/cotrend -maxdepth 3 -path '*/retention/*_summary.json' 2> /dev/null
    # The logs of the chains and of the series.
    find runs -maxdepth 1 -name 'p3_campaign*_chain.log' 2> /dev/null
    find runs -maxdepth 1 -name 'p3_campaign*_watch.log' 2> /dev/null
    find runs -maxdepth 1 -name 'p3_campaign_series.*' 2> /dev/null
} | sort -u > "$list"
if [ ! -s "$list" ]; then
    echo "nothing found under $data; no archive written" >&2
    rm -f "$list"
    exit 1
fi
tar -czf "$out" -T "$list" || exit 1
echo "$(wc -l < "$list" | tr -d ' ') entries from $data"
for want in 'previews/campaign-4/' 'previews/campaign-5/' 'previews/campaign-6/' 'previews/campaign-4@' 'previews/campaign-5@' 'previews/campaign-6@' 'equivalence_report' '_detections.parquet' '_summary.json'; do
    grep -q -- "$want" "$list" || echo "not found, left out: $want"
done
rm -f "$list"
ls -l "$out"
