#!/bin/bash
# Stage-2 vetting of triage survivors (scripts/p4_vetting.py;
# docs/preregistration-2.md, A4 to A6): first one snapshot of every catalogue
# for every star of the list, then one star after another.
#
#   - Each star goes to <data>/previews/vetting2@<commit>/<TIC>/ (the commit of
#     this code): vetting.md (one page), table.csv, figures/, vetting.json
#     (written last). A finished star there is never written over.
#   - The snapshot goes to vetting2@<commit>/runs/<start time>/. A service that
#     does not answer is asked again after an hour; if it still does not, the
#     verdict of every star is withheld (withheld.json). Run the same command
#     again later: the pixel tests and the fits that are done are kept.
#   - A star that fails is written into the log and the next one runs.
#   - The last line says that the script has finished and that nothing is
#     running, whatever happened before it.
#
# Reads the newest stage-2 triage table that lists each star
# (scripts/p4_campaign_triage.sh), its light curves (the campaign's, else from
# MAST) and free, public services only. It searches nothing, starts no chain
# and changes nothing in a campaign or its triage. Minutes to an hour per star.
#
# usage: bash scripts/p4_vetting.sh <TIC> [<TIC>...]
# Log: <data>/runs/p4_vetting.log
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
usage="usage: $0 <TIC> [<TIC>...]"
if [ "$#" -eq 0 ]; then echo "$usage" >&2; exit 2; fi
for tic in "$@"; do
    case "$tic" in *[!0-9]* | '') echo "$usage" >&2; exit 2 ;; esac
done

tag=$(golge_commit "$repo") || exit 2
run=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$data/runs"
log="$data/runs/p4_vetting.log"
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

written=""; withheld=""; failed=""
trap 'say "### STAGE-2 VETTING INTERRUPTED; written: ${written:-none}. Nothing is running any more."; exit 130' INT TERM
say "### STAGE-2 VETTING START TIC $*; code $tag ($(golge_branch "$repo")), run $run; outputs -> $data/previews/vetting2@$tag/"
"$python" scripts/p4_vetting.py snapshot "$run" "$@" > "$log.step" 2>&1
status=$?
cat "$log.step" >> "$log"
say "$(tail -n 1 "$log.step" | cut -c1-400)"
if [ "$status" -ne 0 ]; then
    say "### STAGE-2 VETTING ENDED: no snapshot (exit $status), so no star was vetted. Nothing is running any more."
    exit 1
fi
for tic in "$@"; do
    "$python" scripts/p4_vetting.py star "$run" "$tic" > "$log.step" 2>&1
    status=$?
    cat "$log.step" >> "$log"
    case "$status" in
        0) say "$(tail -n 1 "$log.step" | cut -c1-400)"; written="$written $tic" ;;
        3) say "$(tail -n 1 "$log.step" | cut -c1-400)"; withheld="$withheld $tic" ;;
        *) say "TIC $tic: NOT WRITTEN (exit $status): $(tail -n 1 "$log.step" | cut -c1-300); going on with the next"
           failed="$failed $tic" ;;
    esac
done
trap - INT TERM
say "### STAGE-2 VETTING FINISHED. Verdicts:${written:- none}. Withheld, run again later:${withheld:- none}. Not written:${failed:- none}. Nothing is running any more."
[ -z "$failed$withheld" ]
