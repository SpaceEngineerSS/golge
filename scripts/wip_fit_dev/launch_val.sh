#!/bin/bash
# Detached: the pilot fitter validation from the frozen copy of e77a1bb (idle priority, 2 workers).
data=$(cygpath -u "$LOCALAPPDATA")/golge/Cache; repo=/c/Users/mehme/Desktop/golge; c=e77a1bb; snap=$data/code/$c
[ -d $snap ] || { mkdir -p $snap.partial && git -C $repo archive $c | tar -x -C $snap.partial && mv $snap.partial $snap; }
out=$data/campaigns/pilot/stages/fit_validation_$c; mkdir -p $out
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=$snap/src
cd $snap
"$repo/.venv/Scripts/python.exe" -u scripts/p3_fit_validation.py "$(cygpath -w $out)" --workers 2 >> $out/run.log 2>&1
echo "exit $?" >> $out/run.log
