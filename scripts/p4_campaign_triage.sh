#!/bin/bash
# Stage-2 triage of finished campaigns, one after another
# (scripts/p4_campaign_triage.py; docs/preregistration-2.md, A1 to A3).
#
# Reads each campaign's first look, light curves and search tables and the
# known-object tables, and writes <data>/previews/campaign-<N>/triage2/. It
# never writes into the stage-1 triage, searches nothing and starts no chain.
#
# GOLGE_PREVIEW_TAG=<tag> reads and writes previews/campaign-<N>@<tag>/, for a
# campaign whose reports were written again (scripts/p3_campaign_retriage.sh).
#
# usage: bash scripts/p4_campaign_triage.sh <N> [<N>...]
# Log: <data>/runs/p4_campaign_triage.log
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
usage="usage: $0 <campaign number> [<campaign number>...]"
if [ "$#" -eq 0 ]; then echo "$usage" >&2; exit 2; fi
for number in "$@"; do
    case "$number" in *[!0-9]* | '') echo "$usage" >&2; exit 2 ;; esac
done

commit=$(golge_commit "$repo") || exit 2
mkdir -p "$data/runs"
log="$data/runs/p4_campaign_triage.log"
say() {
    local line; line="$(date -u +%FT%TZ) $*"
    echo "$line" >> "$log"
    echo "$line"
}
python=$(golge_python "${GOLGE_VENV:-$repo/.venv}")
export GOLGE_DATA_DIR
GOLGE_DATA_DIR=$(golge_native "$data")
export GOLGE_CODE_COMMIT="$commit"
export PYTHONPATH
PYTHONPATH=$(golge_native "$repo/src")
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
golge_idle
cd "$repo" || exit 1

failed=""
for number in "$@"; do
    say "campaign-$number: stage-2 triage, code $commit"
    "$python" scripts/p4_campaign_triage.py "campaign-$number" > "$log.step" 2>&1
    status=$?
    cat "$log.step" >> "$log"
    say "campaign-$number: exit $status: $(tail -n 1 "$log.step" | cut -c1-400)"
    [ "$status" -eq 0 ] || failed="$failed $number"
done
say "### STAGE-2 TRIAGE FINISHED. Not written:${failed:- none}."
[ -z "$failed" ]
