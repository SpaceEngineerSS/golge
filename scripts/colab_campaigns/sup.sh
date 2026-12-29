#!/bin/bash
# Run campaigns $* one behind the other: N+1 starts when N's light curves are fetched. A campaign that
# stops (the bases step allows one campaign at a time) is started again; its finished steps are skipped.
D=/content/golge-data; L=/content/camp
st() { echo $D/runs/p3_campaign$1_chain; }
fin() { grep -aq "CHAIN DONE campaign-$1 searched" ${1:+$D/runs/p3_campaign$1_chain.log} 2>/dev/null && [ -f $(st $1)/watch_launched/done ]; }
one() { local n=$1 t=0; while ! fin $n && [ $t -lt 30 ]; do
    while pgrep -f "camp.sh run $n\$" >/dev/null; do sleep 20; done; fin $n && break
    if [ -f $(st $n)/c01_fetch.done ] && [ ! -f $(st $n)/c02_bases.done ]; then
      while pgrep -f "golge.cli.*explore-bases" >/dev/null; do sleep $((15 + n % 5)); done; fi
    t=$((t+1)); echo "$(date -u +%T) campaign $n, start $t"; bash /content/camp.sh run $n >> $L/run$n.log 2>&1; sleep 30; done
  fin $n && echo "$(date -u +%T) campaign $n FINISHED" || echo "$(date -u +%T) campaign $n GAVE UP"; }
for n in "$@"; do one $n & until [ -f $(st $n)/c01_fetch.done ]; do sleep 20; done; done; wait; echo "$(date -u +%T) ALL DONE"
