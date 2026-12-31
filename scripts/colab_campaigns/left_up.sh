#!/bin/bash
# The 3,464 stars left (ADR 0001, addition of 2026-12-31): campaign 37, then 81 (the rest of its field, drawn after
# 37's bases are built), and the one star of campaign 100. Only after corrections.sh has passed. Runs after rest_up.sh
# on the same machine, and again at any time: finished steps are skipped.
R=/content; S=$R/camp; D=$R/golge-data; C=bd58a1d; O=$R/drive/MyDrive/GOLGE/golge-campaigns
say() { echo "$(date -u +%T) $*"; }
grep -qx "CORRECTIONS TEST PASSED" $O/corrections_result.txt 2>/dev/null || { say "the test of the corrections has not passed"; exit 1; }
pgrep -f "^bash $R/sup6.sh" > /dev/null && { say "already running"; exit 0; }
# rest_up.sh makes the code, checks the carry-over rule and writes the starters; here for this commit, without starting.
sed -e "s/C=a14e00a/C=$C/" -e 's/sup3/sup6/g; s/camp3/camp6/g; s/auto5/auto6/g; s/pgrep -f "^bash $R\/sup6.sh" .*exit 0; }/:/' $R/rest_up.sh > $R/rest6.sh
bash $R/rest6.sh dry || exit 1
for f in sup6 camp6 auto6; do grep -q "$C\|camp6" $R/$f.sh || { say "$f.sh is not for $C"; exit 1; }; done
rm -f $S/gaveup37 $S/gaveup81 $S/gaveup100
st() { echo $D/runs/p3_campaign$1_chain; }
fin() { grep -aq "CHAIN DONE campaign-$1 searched" $D/runs/p3_campaign$1_chain.log 2>/dev/null && [ -f $(st $1)/watch_launched/done ]; }
for n in 37 81 100; do w=$(st $n)/watch_launched; [ -d $w ] && [ ! -f $w/done ] && mv $w $w.interrupted-$(date -u +%Y%m%dT%H%M%S); done
# Campaign 100 had used its six rounds, and its reports were written without the one star: both are kept aside.
A=$D/runs/p3_campaign100_rounds-a14e00a # beside the step folder: the chain counts the rounds below it
if ! fin 100 && [ ! -d $A ]; then mkdir $A; find $(st 100) -name "round_*_search.log" -exec mv {} $A/ \;
  [ -d $D/previews/campaign-100 ] && [ ! -d $D/previews/before-the-correction-campaign-100 ] && mv $D/previews/campaign-100 $D/previews/before-the-correction-campaign-100; fi
export HOME=/root GOLGE_DATA_DIR=$D GOLGE_VENV=$R/golge/.venv; unset MPLBACKEND PYTHONPATH
export GOLGE_SERIES_NEW_CODE=1 # 37 and 100 were begun with earlier code; the addition of 2026-12-31 says so, and the series log records it
for n in 100 37 81; do fin $n || bash $R/sup6.sh $n; fin $n || { say "campaign $n not finished"; continue; }
  grep -aq "campaign-$n: exit 0: .*code\|LEFT $n" $S/left_triage.log 2>/dev/null || { (cd $R/golge-$C && bash scripts/p4_campaign_triage.sh $n) && echo "LEFT $n" >> $S/left_triage.log; }
  say "campaign $n searched and triaged: $(grep -a "campaign-$n: exit" $D/runs/p4_campaign_triage.log | tail -1 | cut -c1-260)"; done
say "LEFT DONE"
