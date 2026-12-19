#!/bin/bash
# Pack the files of the data directory that the survey paper needs into one
# archive in the home directory, for one download (paper/TIKE-FILES.md;
# the list is made by scripts/paper_tike_files.py). Reads only; changes
# nothing in the data directory. Searches nothing and starts nothing.
#
# usage: bash scripts/tike_pack_paper.sh [output archive]
#        (default: ~/golge-paper.tar.gz)
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
out=${1:-$HOME/golge-paper.tar.gz}
python=$(golge_python "${GOLGE_VENV:-$repo/.venv}")
list=$(mktemp)
"$python" "$repo/scripts/paper_tike_files.py" "$(golge_native "$data")" > "$list" || {
    echo "the list could not be made; no archive written" >&2
    rm -f "$list"
    exit 1
}
if [ ! -s "$list" ]; then
    echo "nothing found under $data; no archive written" >&2
    rm -f "$list"
    exit 1
fi
cd "$data" || exit 1
tar -czf "$out" -T "$list" || exit 1
echo "$(wc -l < "$list" | tr -d ' ') files from $data"
for want in 'campaign-20/selection.parquet' 'second_look.csv' 'eb_candidates.csv' 'previews/vetting@' 'previews/followup@' 'cache/tesscut/' '_points.parquet'; do
    grep -q -- "$want" "$list" || echo "not found, left out: $want"
done
rm -f "$list"
ls -l "$out"
