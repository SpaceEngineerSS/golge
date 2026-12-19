#!/bin/bash
# Vet triage survivors, one star after another, with the tests pre-registered
# in docs/reports/p3-vetting.md, Part A (scripts/p3_vetting.py): pixels and
# centroid (T1), Gaia neighbours (T2), a transit fit (T3), the two events and
# the periods of a duo (T4), two apertures (T5, the stars of
# [vetting] aperture_test_tics) and catalogues (T6), then the verdict (A3).
#
# Reads the newest triage table that lists each star, its light curves (the
# campaign's, else from MAST), TESScut cutouts, the TIC, Gaia DR3 at ESA, VSX
# from VizieR at CfA and SIMBAD's TAP mirrors: free, public data only. It
# searches nothing, starts no chain and changes nothing in a campaign, its
# triage or any threshold. Some minutes to an hour per star (the fits).
#
#   - Each star goes to <data>/previews/vetting@<commit>/<TIC>/ (the commit of
#     this code): vetting.md (one page), table.csv, figures/, vetting.json
#     (written last). A finished star there is never written over.
#   - A star that fails is written into the log and the next one runs.
#   - The last line says that the script has finished and that nothing is
#     running, whatever happened before it.
#
# usage: bash scripts/p3_vetting.sh <TIC> [<TIC>...]
# Log: <data>/runs/p3_vetting.log
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
usage="usage: $0 <TIC> [<TIC>...]"

list=""
for word in "$@"; do
    case "$word" in
        *[!0-9]* | '') echo "$usage" >&2; exit 2 ;;
        *) list="$list $word" ;;
    esac
done
list=$(echo $list)
if [ -z "$list" ]; then echo "$usage" >&2; exit 2; fi

tag=$(golge_commit "$repo") || exit 2
mkdir -p "$data/runs"
log="$data/runs/p3_vetting.log"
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
trap 'say "### VETTING INTERRUPTED after $(minutes) min; written: ${written:-none}. Nothing is running any more."; exit 130' INT TERM
say "### VETTING START TIC $list; code $tag ($(golge_branch "$repo")); outputs -> $data/previews/vetting@$tag/<TIC>"
for tic in $list; do
    "$python" scripts/p3_vetting.py "$tic" > "$log.step" 2>&1
    status=$?
    cat "$log.step" >> "$log"
    if [ "$status" -eq 0 ]; then
        say "$(tail -n 1 "$log.step" | cut -c1-400)"
        written="$written $tic"
    else
        say "TIC $tic: NOT WRITTEN (exit $status): $(tail -n 1 "$log.step" | cut -c1-300); going on with the next"
        failed="$failed $tic"
    fi
done
trap - INT TERM
say "### VETTING FINISHED in $(minutes) min. Written: TIC${written:- none}. Not written: TIC${failed:- none}. Nothing is running any more: the server can be stopped."
[ -z "$failed" ]
