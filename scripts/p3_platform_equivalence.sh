#!/bin/bash
# Run the platform-equivalence check (scripts/p3_platform_equivalence.py)
# with this machine's settings and environment, at idle priority.
#
# usage: bash scripts/p3_platform_equivalence.sh [run|compare|reference]   (default: run)
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir) || exit 2
GOLGE_DATA_DIR=$(golge_native "$data")
export GOLGE_DATA_DIR
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
golge_idle
cd "$repo" || exit 1
PYTHONPATH="$repo/src" "$(golge_python "${GOLGE_VENV:-$repo/.venv}")" scripts/p3_platform_equivalence.py "${1:-run}"
