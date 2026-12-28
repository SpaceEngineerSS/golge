#!/bin/bash
# The fold 2 gate on Colab. usage: bash exam.sh setup|install|test|bases|save|run STEP|score
set -euo pipefail
D=/content/drive/MyDrive/GOLGE; X=/content/exam; R=$X/golge; HERE=$(cd "$(dirname "$0")" && pwd)
export PYTHONUNBUFFERED=1 GOLGE_DATA_DIR=$X/data; unset MPLBACKEND PYTHONPATH || true
PY=$R/.venv/bin/python
say() { echo "$(date -u +%H:%M:%SZ) === $*"; }
save() { # everything new since setup, one archive per call, to Drive
  mkdir -p "$D/golge-exam/out"; local f=$X/save.tgz
  (cd $X && mkdir -p data/runs && find data/campaigns data/runs -type f -newer $X/start ! -name run.lock ! -name '*.partial' ! -path '*/gate/lightcurves/*' ! -path '*/tiles/*' -print0 | tar czf $f --null -T - )
  cp $f "$D/golge-exam/out/${1}.tgz.part" && mv "$D/golge-exam/out/${1}.tgz.part" "$D/golge-exam/out/${1}.tgz"; cp $X/*.log "$D/golge-exam/out/" 2>/dev/null || true
  say "saved $1: $(du -h $f | cut -f1)"; }
case $1 in
setup)
  mkdir -p $X/data; nproc; free -g | sed -n 2p
  [ -d $R ] || git clone -q https://github.com/SpaceEngineerSS/golge.git $R
  cd $R; git checkout -q --detach origin/main; git diff --quiet 77da38f HEAD -- src configs && say "code $(git rev-parse --short HEAD), src and configs as in 77da38f"
  cp $HERE/p4_*.py $R/scripts/; python3 -m pip install -q uv; uv sync -q --frozen --no-dev --python 3.12 --python-preference only-managed; say "environment ready"
  say "unpacking"; cp $D/golge-exam/golge-exam-data.tar.gz $X/; cp $D/golge-exam/golge-exam-files.csv $X/ 2>/dev/null || true; sha256sum $X/golge-exam-data.tar.gz; tar xzf $X/golge-exam-data.tar.gz -C $X/data; rm $X/golge-exam-data.tar.gz
  say "archive whole (gzip checksum): $(find $X/data -type f | wc -l) files"
  [ -f $X/golge-exam-files.csv ] && $PY - <<'P' || say "file list not checked"
import csv,hashlib,pathlib
from concurrent.futures import ThreadPoolExecutor
root=pathlib.Path("/content/exam/data"); rows=list(csv.reader(open("/content/exam/golge-exam-files.csv",encoding="utf-8-sig")))
rows=[r for r in rows if len(r)>=3 and len(r[-1])==64]
def ok(r):
    p=root/r[0].replace("\\","/"); return p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==r[-1]
bad=[r[0] for r,g in zip(rows,ThreadPoolExecutor(8).map(ok,rows)) if not g]
print(len(rows),"files listed,",len(bad),"wrong or missing",bad[:5]); raise SystemExit(bool(bad) or not rows)
P
  say "copy for the test"; cp -r $X/data $X/test; touch $X/start; say "SETUP DONE";;
install)
  cd $R; mkdir -p $X/fold2; cp -r $D/golge-fold2/. $X/fold2/; say "Colab fetch copied"
  $PY scripts/p4_gate_v2_fold2.py keep
  $PY scripts/p4_fold2_colab_fetch.py bring-back $X/fold2 fold2
  $PY $HERE/count_files.py $X/fold2 | tee $X/count_files.log
  $PY scripts/p4_fold2_colab_fetch.py bring-back $X/fold2 fold2 --install
  $PY scripts/p4_gate_v2_fold2_colab.py fetch
  $PY scripts/p4_gate_v2_fold2_colab.py freeze-bases
  $PY -c "
import sys; sys.path.insert(0,'scripts'); import p4_fold2_tiles as T
k=T.pending(); print(len(k),'CCD-sectors to draw:',[T.key_name(a) for a,_ in k])"
  save install; say "INSTALL DONE";;
list) cd $R; cp $HERE/p4_*.py scripts/; $PY -c "
import sys; sys.path.insert(0,'scripts'); import p4_fold2_tiles as T
k=T.pending(); print(len(k),'CCD-sectors to draw:',[T.key_name(a) for a,_ in k])"; save install; say "INSTALL DONE";;
test)
  cd $R; export GOLGE_DATA_DIR=$X/test
  $PY scripts/p4_fold2_tiles.py verify 6 || say "TILE TEST: look at this"
  $PY scripts/p4_fold_hash.py
  $PY scripts/p3_platform_equivalence.py run | tail -40 || say "SEARCH TEST: look at this"
  $PY scripts/p4_fold2_colab_test.py fits || say "FIT TEST: look at this"
  say "TEST DONE";;
bases)
  cd $R; cp $HERE/p4_*.py scripts/; export GOLGE_EXAM_PRODUCTS=$X/products GOLGE_EXAM_READY=$X/ready
  count() { ls $X/ready | wc -l; }; mkdir -p $X/ready; rm -f $X/ready/*
  n=$($PY -c "
import sys; sys.path.insert(0,'scripts'); import p4_fold2_tiles as T; print(len(T.pending()))")
  say "$n CCD-sectors"; done=0
  $PY scripts/p4_fold2_tiles.py fill > $X/tiles.log 2>&1 &
  $PY scripts/p4_fold2_ahead.py run > $X/ahead.log 2>&1 & A=$!
  trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
  while [ $done -lt $n ]; do
    until [ $(count) -gt $done ]; do
      kill -0 $A 2>/dev/null || [ $(count) -gt $done ] || { say "AHEAD STOPPED"; tail -5 $X/tiles.log $X/ahead.log; exit 1; }; sleep 1; done
    now=$(count)
    $PY scripts/p4_gate_v2_fold2_colab.py bases > $X/basis.log 2>&1 || { tail -20 $X/basis.log; exit 1; }
    cat $X/basis.log >> $X/bases_all.log; grep 'basis .*n_basis' $X/basis.log | cut -c1-150; done=$now; say "$done of $n"
    save bases
  done
  unset GOLGE_EXAM_READY
  $PY scripts/p4_gate_v2_fold2_colab.py check-bases; save bases; say "BASES DONE";;
products) cd $R; cp $HERE/p4_*.py scripts/; export GOLGE_EXAM_PRODUCTS=$X/products GOLGE_EXAM_READY=$X/ready; $PY -W ignore scripts/p4_fold2_ahead.py check;;
fitcheck) # the synthetic validation fits, once; decides where the fold 2 fits run
  [ ! -f $X/fitcheck.done ] || { say "the check has run already: $(tail -1 $X/fitcheck.log)"; exit 1; }
  tar xzf $D/golge-exam/golge-fitcheck.tar.gz -C $X/test/campaigns; cd $R; cp $HERE/p4_*.py scripts/
  GOLGE_DATA_DIR=$X/test $PY -W ignore scripts/p4_fold2_fit_check.py > $X/fitcheck.log 2>&1 || true
  tail -25 $X/fitcheck.log; grep -q '^FIT CHECK ' $X/fitcheck.log && touch $X/fitcheck.done
  (cd $X/test/campaigns/pilot/stages && tar czf "$D/golge-exam/out/fitcheck.tgz" colab_fit_check_*); cp $X/fitcheck.log "$D/golge-exam/out/"; say "FIT CHECK DONE";;
run) cd $R; [ "$2" != evaluate ] || grep -q '^FIT CHECK PASSED' $X/fitcheck.log || { say "refused: the fit check has not passed, so the fits belong on the development machine"; exit 1; }
  $PY scripts/p4_gate_v2_fold2_colab.py $2; save $2; say "$2 DONE";;
save) save manual;;
fits) cd $R; cp $HERE/p4_*.py scripts/; export GOLGE_DATA_DIR=$X/test; $PY scripts/p4_fold_hash.py; $PY -W ignore scripts/p4_fold2_colab_test.py fits; say "FITS DONE";;
scatter) cd $R; cp $HERE/p4_*.py scripts/; export GOLGE_DATA_DIR=$X/test; $PY -W ignore scripts/p4_fold2_fit_scatter.py; say "SCATTER DONE";;
*) sed -n 2p $0;;
esac
