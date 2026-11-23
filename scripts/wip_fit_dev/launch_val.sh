#!/bin/bash
# Detached: the pilot fitter validation and the development run, from the frozen copy of 4e4762a.
data=$(cygpath -u "$LOCALAPPDATA")/golge/Cache; repo=/c/Users/mehme/Desktop/golge; c=4e4762a; snap=$data/code/$c
s=/c/Users/mehme/AppData/Local/Temp/claude/b8c4a5196fcd81b3/531d1caa-6e98-45cb-a135-c95f64fba9f9/scratchpad
[ -d $snap ] || { mkdir -p $snap.partial && git -C $repo archive $c | tar -x -C $snap.partial && mv $snap.partial $snap; }
out=$data/campaigns/pilot/stages/fit_validation_$c; mkdir -p $out
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=$snap/src
cd $snap
"$repo/.venv/Scripts/python.exe" -u $s/dev_run.py "$(cygpath -w $s/dev)" > $s/dev/dev_run.log 2>&1 &
"$repo/.venv/Scripts/python.exe" -u scripts/p3_fit_validation.py "$(cygpath -w $out)" --workers 2 > $out/run.log 2>&1
echo "exit $?" >> $out/run.log
wait
