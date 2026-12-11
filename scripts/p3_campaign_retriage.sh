#!/bin/bash
# Write the first look and the triage of a finished campaign again, from its
# existing search outputs, without searching anything: minutes, not hours.
# For a campaign whose triage rules have changed since its reports were
# written (docs/reports/p3-triage-recovery.md).
#
# usage: bash scripts/p3_campaign_retriage.sh <N> [tag]
#
# The reports go to <data>/previews/campaign-<N>@<tag>/ (tag: the code's
# commit unless given), beside the campaign's first reports and never over
# them: if that directory exists the script stops. It reads the campaign's
# selection, light curves and search tables and the known-object tables;
# it changes nothing in the campaign's directory and starts no chain.
set -u
case "${1:-}" in
    '' | *[!0-9]*) echo "usage: $0 <campaign number> [tag]" >&2; exit 2 ;;
esac
name="campaign-$1"
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
tag=${2:-$(golge_commit "$repo")} || exit 2
out="$data/previews/$name@$tag"
searched=$(find "$data/campaigns/$name/search/observed" -maxdepth 1 -name 'tic*_summary.json' 2> /dev/null | wc -l | tr -d ' ')
if [ "$searched" -eq 0 ]; then
    echo "$name has no search output under $data/campaigns/$name/search/observed; nothing written" >&2
    exit 1
fi
if [ -e "$out" ]; then
    echo "$out exists; nothing written (give another tag as the second argument)" >&2
    exit 1
fi
python=$(golge_python "${GOLGE_VENV:-$repo/.venv}")
export GOLGE_DATA_DIR
GOLGE_DATA_DIR=$(golge_native "$data")
export GOLGE_PREVIEW_TAG="$tag"
export PYTHONPATH
PYTHONPATH=$(golge_native "$repo/src")
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
golge_idle
cd "$repo" || exit 1
echo "$name: $searched stars searched; code $(golge_commit "$repo") ($(golge_branch "$repo")); reports -> $out"
"$python" scripts/p3_campaign1_first_look.py "$name" || exit $?
"$python" scripts/p3_campaign_triage.py "$name" || exit $?
echo "written: $out/triage/triage.md, $out/triage/triage_tces.csv, $out/triage/survivors/"
