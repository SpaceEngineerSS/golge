#!/bin/bash
# The test (i) of ADR 0001, addition of 2026-12-31: the development stars searched with the code before and after
# the two corrections, on this machine ("compare": only compares again); every table must be identical. Ends with "CORRECTIONS TEST PASSED" or "... FAILED".
OLD=a14e00a; NEW=bd58a1d
D=/content/golge-data; T=/content/corrections; PY=/content/golge/.venv/bin/python; O=/content/drive/MyDrive/GOLGE/golge-campaigns
export HOME=/root GOLGE_DATA_DIR=$D OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1; unset MPLBACKEND PYTHONPATH
mkdir -p $T; G=$T/code; [ -d $G/.git ] || git clone -q -b main https://github.com/SpaceEngineerSS/golge $G || exit 1
E=$(ls -d $D/campaigns/equivalence* | head -1); [ -n "$E" ] || { echo "no equivalence campaign here"; exit 1; }
[ "$1" = compare ] || [ -d $T/kept ] || mv $E $T/kept
for c in $OLD $NEW; do
  [ "$1" = compare ] && break
  rm -rf $E $T/out-$c; git -C $G checkout -q $c || exit 1
  (cd $G && PYTHONPATH=$G/src GOLGE_CODE_COMMIT=$c $PY scripts/p3_platform_equivalence.py run) > $T/run-$c.log 2>&1; echo "$(date -u +%T) $c: exit $? $(grep -a VERDICT $T/run-$c.log)"
  mv $E $T/out-$c
done
[ -d $T/kept ] && mv $T/kept $E
$PY - $T/out-$OLD/search/observed $T/out-$NEW/search/observed <<'Y' | tee $T/result.txt
import json, sys
from pathlib import Path
import pandas as pd
a, b = (Path(p) for p in sys.argv[1:3])
# What names the run and not the result: its id, its times, and the hash of the whole configuration, which differs
# because the table of campaign 81 was added (configs/equivalence.toml [compare] ignore leaves the hash out too).
RUN = {"run_id", "config_hash", "seconds"}
names = sorted(p.name for p in a.iterdir()); bad = [] if names == sorted(p.name for p in b.iterdir()) else ["the files differ"]
stars, tables, skipped = set(), 0, set()
def differ(x, y, where):
    if isinstance(x, dict) and isinstance(y, dict):
        for k in sorted(set(x) | set(y)):
            if k in RUN: skipped.add(k); continue
            differ(x.get(k), y.get(k), f"{where}.{k}")
    elif json.dumps(x, sort_keys=True) != json.dumps(y, sort_keys=True): bad.append(f"{where}: {str(x)[:60]} | {str(y)[:60]}")
for n in names:
    if not (b / n).is_file(): continue
    stars.add(n.split("_")[0])
    if n.endswith(".parquet"):
        x, y = pd.read_parquet(a / n), pd.read_parquet(b / n); tables += 1
        cols = [c for c in x.columns if c not in RUN]; skipped |= set(x.columns) & RUN
        try: pd.testing.assert_frame_equal(x[cols], y[[c for c in y.columns if c not in RUN]], check_exact=True)
        except AssertionError as error: bad.append(f"{n}: {str(error)[:200]}")
    elif n.endswith(".json"): differ(json.loads((a / n).read_text()), json.loads((b / n).read_text()), n)
print(f"{len(stars)} stars, {len(names)} files, {tables} tables compared with no tolerance; left out as naming the run: {sorted(skipped)}")
print("\n".join(bad[:20]))
print("CORRECTIONS TEST PASSED" if not bad and stars and tables else "CORRECTIONS TEST FAILED")
Y
cp $T/result.txt $O/corrections_result.txt; cp $T/run-*.log $O/
