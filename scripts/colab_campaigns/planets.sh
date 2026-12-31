#!/bin/bash
# docs/reports/p4-planet-recovery.md on Colab: plan, check, run, report; goes on where it stopped.
# usage: planets.sh <commit>
set -uo pipefail
# nproc without --all obeys OMP_NUM_THREADS and would say 1 here
export HOME=/root GOLGE_DATA_DIR=/content/golge-data GOLGE_CODE_COMMIT=$1 PYTHONUNBUFFERED=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
unset MPLBACKEND PYTHONPATH
until [ -f /content/camp/restored.ok ]; do sleep 10; done
G=/content/golge-planets
[ -d $G/.git ] || git clone -q https://github.com/SpaceEngineerSS/golge $G || exit 1
git -C $G fetch -q; git -C $G checkout -q "$1" || exit 1
cd $G || exit 1
for step in plan check run report; do
    echo "=== $step $(date -u +%T)"
    PYTHONPATH=$G/src nice -n 5 /content/golge/.venv/bin/python scripts/p4_planet_recovery.py $step "$(nproc --all)" || { echo "PLANETS STOPPED AT $step"; exit 1; }
done
echo "PLANETS DONE $(date -u +%T)"
