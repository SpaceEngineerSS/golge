#!/bin/bash
# Count a finished campaign's promoted TCEs that name a given sector
# (scripts/p3_campaign_sector_tces.py). Reads the triage table; writes
# nothing.
#
# usage: bash scripts/p3_campaign_sector_tces.sh <N> <sector>
set -u
case "${1:-}${2:-}" in
    '' | *[!0-9]*) echo "usage: $0 <campaign number> <sector>" >&2; exit 2 ;;
esac
[ -n "${2:-}" ] || { echo "usage: $0 <campaign number> <sector>" >&2; exit 2; }
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
export GOLGE_DATA_DIR
GOLGE_DATA_DIR=$(golge_native "$data")
export PYTHONPATH
PYTHONPATH=$(golge_native "$repo/src")
cd "$repo" || exit 1
"$(golge_python "${GOLGE_VENV:-$repo/.venv}")" scripts/p3_campaign_sector_tces.py "campaign-$1" "$2"
