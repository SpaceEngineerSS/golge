#!/bin/bash
# Campaigns 65 to 108 (the rest of the fields). Runs after all.sh on a new machine, and again at any time.
R=${R:-/content}; S=$R/camp; D=$R/golge-data; C=a14e00a; N=$R/golge-$C; G=$R/clone-$C
export HOME=/root GOLGE_DATA_DIR=$D GOLGE_VENV=${V:-/content/golge/.venv}; unset MPLBACKEND PYTHONPATH
say() { echo "$(date -u +%T) $*"; }
pgrep -f "^bash $R/sup3.sh" > /dev/null && { say "65 to 108 already run here"; exit 0; }
[ -d $G/.git ] || git clone -q -b main https://github.com/SpaceEngineerSS/golge $G || exit 1; git -C $G checkout -q -- . ; git -C $G checkout -q -B main $C || exit 1
[ -f $N/ARCHIVE_COMMIT ] || { mkdir -p $N; git -C $G archive --add-virtual-file="ARCHIVE_COMMIT:commit=$(git -C $G rev-parse HEAD)
short=$C
branch=main
detached=no
archived_utc=$(date -u +%FT%TZ)
" HEAD | tar x -C $N || exit 1; }
. $N/scripts/lib_platform.sh; F=$(golge_freeze $N $D) || exit 1
for d in $F $G; do sed -i -e '/^\[campaign.night_mode\]/,/^workers = /s/^workers = 4$/workers = 8/' -e 's/^tic_box_budget_s = 900.0$/tic_box_budget_s = 1.0/' $d/configs/runtime.toml; done
cmp $N/uv.lock $R/golge/uv.lock || exit 1; diff $N/configs/runtime.toml $F/configs/runtime.toml
(cd $G && PYTHONPATH=$G/src $GOLGE_VENV/bin/python - <<'Y') || { say "CARRY-OVER RULE REFUSED"; exit 1; }
from pathlib import Path
from golge.validation import carryover as c
r = Path("."); f = c._configs(r, c.BASELINE["configs_tree"]) + c._source(r, c.BASELINE["src_tree"]) + c._lock(r, c.BASELINE["uv_lock"])
print("carry-over:", len(f), "differences, refused:", [str(x) for x in f if not x.allowed]); raise SystemExit(0 if c.holds(f) else 1)
Y
sed -e "s/golge-349be30/golge-$C/g" -e "s|^run) shift; cd \$R;|run) shift; cd \$R; for n in \"\$@\"; do q=\$D/runs/p3_campaign\${n}_chain; mkdir -p \$q; [ -f \$q/c00_select.done ] \|\| { GOLGE_CAMPAIGN=campaign-\$n PYTHONPATH=$F/src $GOLGE_VENV/bin/python $F/scripts/p4_rest_select.py > \$q/c00_select.log 2>\&1 \&\& echo 0 > \$q/c00_select.done; } \|\| { say \"SELECT FAILED \$n\"; tail -3 \$q/c00_select.log; exit 1; }; done;|" $R/camp2.sh > $R/camp3.sh
sed "s/camp2.sh/camp3.sh/g" $R/sup2.sh > $R/sup3.sh
sed -e "s/golge-349be30/golge-$C/g" -e 's/seq 33 64/echo $(seq 65 80) $(seq 83 108)/' $R/auto4.sh > $R/auto5.sh
[ "$1" = dry ] && exit 0
fin() { grep -aq "CHAIN DONE campaign-$1 searched" $D/runs/p3_campaign$1_chain.log 2>/dev/null && [ -f $D/runs/p3_campaign$1_chain/watch_launched/done ]; }
todo=""; for n in $(seq 65 80) $(seq 83 108); do w=$D/runs/p3_campaign${n}_chain/watch_launched
  [ -d $w ] && [ ! -f $w/done ] && mv $w $w.interrupted-$(date -u +%Y%m%dT%H%M%S); fin $n || [ -f $S/gaveup$n ] || todo="$todo $n"; done; say "to do:$todo"
setsid nohup bash $R/sup3.sh $todo > $S/sup3.log 2>&1 &
pgrep -f "^bash $R/auto5.sh" > /dev/null || setsid nohup bash $R/auto5.sh > $S/auto5.log 2>&1 &
sleep 1; say "STARTED"
