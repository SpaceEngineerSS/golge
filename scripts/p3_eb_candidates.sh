#!/bin/bash
# Write the eclipsing-binary candidates of finished campaigns, one after
# another: the promoted single and duo TCEs that the stellar-depth rule
# removed, that the star's second product confirms and that no artefact,
# edge or same-time rule marks, each marked known or not known, with the
# validation on the known eclipsing binaries among the searched stars and one
# figure per event (docs/reports/p3-eb-candidates.md; scripts/p3_eb_candidates.py).
#
# Reads each campaign's triage table, the light curves of the listed stars,
# the known-object tables and one VSX cone per field from VizieR. It searches
# nothing, starts no chain, and changes nothing in a campaign's directory or
# in its triage reports. Minutes per campaign.
#
#   - The reports go to <data>/previews/campaign-<N>@<commit>/eb_candidates/
#     (the commit of this code). A finished report there is never written over.
#   - A campaign that fails is written into the log and the next one runs.
#   - The last line says that the script has finished and that nothing is
#     running, whatever happened before it.
#
# usage: bash scripts/p3_eb_candidates.sh <N> [<N>...]     (also "4-14")
# Log: <data>/runs/p3_eb_candidates.log
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
usage="usage: $0 <N> [<N>...] (numbers or a range such as 4-14)"

list=""
for word in "$@"; do
    case "$word" in
        *[!0-9-]* | '' | -* | *- | *-*-*) echo "$usage" >&2; exit 2 ;;
        *-*)
            first=${word%-*}; last=${word#*-}
            if [ "$first" -gt "$last" ]; then echo "$usage: the range $word runs backwards" >&2; exit 2; fi
            n=$first
            while [ "$n" -le "$last" ]; do list="$list $n"; n=$((n + 1)); done ;;
        *) list="$list $word" ;;
    esac
done
list=$(echo $list)
if [ -z "$list" ]; then echo "$usage" >&2; exit 2; fi

tag=$(golge_commit "$repo") || exit 2
mkdir -p "$data/runs"
log="$data/runs/p3_eb_candidates.log"
say() {
    local line; line="$(date -u +%FT%TZ) $*"
    echo "$line" >> "$log"
    echo "$line"
}
python=$(golge_python "${GOLGE_VENV:-$repo/.venv}")
export GOLGE_DATA_DIR
GOLGE_DATA_DIR=$(golge_native "$data")
export GOLGE_PREVIEW_TAG="$tag"
export PYTHONPATH
PYTHONPATH=$(golge_native "$repo/src")
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
golge_idle
cd "$repo" || exit 1

began=$(date +%s)
written=""
failed=""
minutes() { echo $((($(date +%s) - began + 59) / 60)); }
trap 'say "### EB CANDIDATES INTERRUPTED after $(minutes) min; written: ${written:-none}. Nothing is running any more."; exit 130' INT TERM
say "### EB CANDIDATES START campaigns $list; code $tag ($(golge_branch "$repo")); reports -> $data/previews/campaign-<N>@$tag/eb_candidates"
for n in $list; do
    "$python" scripts/p3_eb_candidates.py "campaign-$n" > "$log.step" 2>&1
    status=$?
    if [ "$status" -eq 0 ]; then
        say "$(tail -n 1 "$log.step" | cut -c1-300)"
        written="$written $n"
    else
        say "campaign-$n: NOT WRITTEN (exit $status): $(tail -n 1 "$log.step" | cut -c1-300); going on with the next"
        failed="$failed $n"
    fi
done
trap - INT TERM
say "### EB CANDIDATES FINISHED in $(minutes) min. Written: campaigns${written:- none}. Not written: campaigns${failed:- none}. Nothing is running any more: the server can be stopped."
[ -z "$failed" ]
