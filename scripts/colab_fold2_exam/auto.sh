#!/bin/bash
# Waits on Colab for the public amendment, then runs the search and the fit check, each once.
# It scores nothing: evaluate and report are started by hand after both have been looked at.
X=/content/exam; H=$(cd "$(dirname "$0")" && pwd); L=$X/run.log
say() { echo "$(date -u +%H:%M:%SZ) AUTO $*" | tee -a $L; }
amended() { git -C $X/golge fetch -q origin main && git -C $X/golge show FETCH_HEAD:docs/reports/p4-gate-v2-proposal.md | grep -q "Amendment, 2026-12-28"; }
until grep -q "BASES DONE" $L; do sleep 10; done
say "bases done, waiting for the amendment"
until amended; do sleep 30; done
say "amendment is public: $(git -C $X/golge log -1 --format=%h FETCH_HEAD)"
s=0; f=0
while [ $s = 0 ] || [ $f = 0 ]; do
  if [ $s = 0 ]; then s=1; bash $H/exam.sh run search 2>&1 | tee $X/search.log | tail -3 | tee -a $L; say "search ended"
  elif [ -f /content/drive/MyDrive/GOLGE/golge-exam/golge-fitcheck.tar.gz ]; then f=1; bash $H/exam.sh fitcheck 2>&1 | tail -3 | tee -a $L; say "fit check ended"
  else sleep 20; fi
done
say "ALL DONE"
