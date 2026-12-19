#!/bin/bash
# Follow up one vetted single event with the steps pre-registered in
# docs/reports/p3-vetting.md, Part D (scripts/p3_followup.py): every TESS
# observation and a second event (F1), the periods the data allow with their
# posterior mass (F2), SuperWASP, ZTF, ASAS-SN Sky Patrol V3 and Gaia epoch
# photometry folded on them (F3), a PRF fit of the target and its neighbour
# (F4), the catalogues of both stars (F5), and a draft ExoFOP row for the
# author to review (F6). Nothing is submitted anywhere.
#
# Reads the newest triage table that lists the star, MAST (light curves,
# TESScut, TIC, PRF models), HEASARC, Gaia at ESA, SuperWASP at CERIT, ZTF at
# IRSA, ASAS-SN Sky Patrol V3, VizieR at CfA and SIMBAD's TAP mirrors: free,
# public data without accounts. It searches nothing, starts no chain and
# changes nothing in a campaign, its triage or any threshold. Tens of
# minutes (the fit, the downloads and the period grid).
#
#   - The outputs go to <data>/previews/followup@<commit>/<TIC>/ (the commit
#     of this code): followup.md (one page), tables, figures/, archives/,
#     ctoi_draft.txt and followup.json (written last). A finished star there
#     is never written over.
#   - A service that does not answer is named in followup.md; the step goes
#     on without it.
#   - The last line says that the script has finished and that nothing is
#     running, whatever happened before it.
#
# usage: bash scripts/p3_followup.sh <TIC>
# Log: <data>/runs/p3_followup.log
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
usage="usage: $0 <TIC>"

list=""
for word in "$@"; do
    case "$word" in
        *[!0-9]* | '') echo "$usage" >&2; exit 2 ;;
        *) list="$list $word" ;;
    esac
done
list=$(echo $list)
if [ -z "$list" ] || [ "$(echo $list | wc -w)" -ne 1 ]; then echo "$usage" >&2; exit 2; fi

tag=$(golge_commit "$repo") || exit 2
mkdir -p "$data/runs"
log="$data/runs/p3_followup.log"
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
trap 'say "### FOLLOW-UP INTERRUPTED after $(minutes) min; written: ${written:-none}. Nothing is running any more."; exit 130' INT TERM
say "### FOLLOW-UP START TIC $list; code $tag ($(golge_branch "$repo")); outputs -> $data/previews/followup@$tag/<TIC>"
for tic in $list; do
    "$python" scripts/p3_followup.py "$tic" > "$log.step" 2>&1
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
say "### FOLLOW-UP FINISHED in $(minutes) min. Written: TIC${written:- none}. Not written: TIC${failed:- none}. Nothing is running any more: the server can be stopped."
[ -z "$failed" ]
