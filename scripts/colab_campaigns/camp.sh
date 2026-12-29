#!/bin/bash
# Campaigns of stage 2 on Google Colab, with the kit of scripts/make_kit.sh and
# the project's own scripts, unchanged. usage: camp.sh setup|equiv|run N...|save|saver|restore|status
set -uo pipefail
K=/content/drive/MyDrive/GOLGE/golge-kit-21; O=/content/drive/MyDrive/GOLGE/golge-campaigns
export HOME=/root PYTHONUNBUFFERED=1 GOLGE_DATA_DIR=/content/golge-data; unset MPLBACKEND PYTHONPATH
R=/content/golge; D=$GOLGE_DATA_DIR; S=/content/camp; mkdir -p $S
say() { echo "$(date -u +%H:%M:%SZ) === $*"; }
save() { # what changed since the last save, as one archive on Drive (no raw files, no code copy)
  mkdir -p "$O/parts"; exec 9> $S/save.lock; flock 9 # one save at a time: two at once spoiled an archive on 2026-12-29
  local t; t=$(date -u +%Y%m%dT%H%M%S); touch $S/next
  (cd $D && find campaigns previews runs known catalogs manifests -type f -newer $S/last ! -name run.lock ! -name '*.partial*' -print0 2>/dev/null) > $S/list
  if [ -s $S/list ]; then
    tar czf $S/p.tgz --hard-dereference -C $D --null -T $S/list --ignore-failed-read 2> $S/tar.err; [ $? -le 1 ] || { say "SAVE FAILED"; tail -2 $S/tar.err; exec 9>&-; return 1; }
    gzip -t $S/p.tgz && cp $S/p.tgz "$O/parts/$t.tgz.part" && [ "$(stat -c%s $S/p.tgz)" = "$(stat -c%s "$O/parts/$t.tgz.part")" ] && mv "$O/parts/$t.tgz.part" "$O/parts/$t.tgz" || { say "SAVE FAILED"; exec 9>&-; return 1; }
    say "saved $(tr -cd '\0' < $S/list | wc -c) files, $(du -h $S/p.tgz | cut -f1)"; rm -f $S/p.tgz
  fi
  mv $S/next $S/last; cp $S/*.log "$O/" 2>/dev/null; exec 9>&-; return 0; }
case ${1:-} in
setup)
  nproc; free -g | sed -n 2p; df -h /content | tail -1
  cp $K/golge-code.tar.gz $K/golge-data.tar.gz $S/ || exit 1
  sha256sum -c - <<X || exit 1
a0832485192c869ff64198ed98055e1cddc9fec6b2ec6a7f916162e8eb1eaa3a  $S/golge-code.tar.gz
fc7e120606644aeef88b5c4990a2d8758dff2f87c0aa29c2b41df89d254bd68c  $S/golge-data.tar.gz
X
  mkdir -p $R; tar tzf $S/golge-code.tar.gz | head -3
  tar xzf $S/golge-code.tar.gz -C $R; [ -f $R/ARCHIVE_COMMIT ] || { d=$(ls -d $R/*/ | head -1); mv $d* $d.[!.]* $R/ 2>/dev/null; }
  cat $R/ARCHIVE_COMMIT; grep -q '^short=df49066' $R/ARCHIVE_COMMIT || { say "wrong commit"; exit 1; }
  bash $R/scripts/linux_install.sh $S/golge-data.tar.gz || exit 1
  touch $S/last; say "SETUP DONE";;
equiv) cd $R; bash scripts/p3_platform_equivalence.sh run > $S/equiv.log 2>&1; rc=$?; tail -30 $S/equiv.log; save; say "EQUIV DONE, exit $rc";;
run) shift; cd $R; say "campaigns $* with code $(sed -n 's/^short=//p' ARCHIVE_COMMIT)"
  GOLGE_QUEUE_ENABLED=1 bash scripts/p3_campaign_series.sh "$@"; say "RUN ENDED, exit $?"; save;;
saver) while sleep 600; do save; done;;
save) save;;
restore) for f in "$O"/parts/*.tgz; do tar xzf "$f" -C $D || say "cannot read $f"; done; touch $S/last; say "RESTORED $(ls "$O"/parts/*.tgz | wc -l) parts";;
status) uptime; free -g | sed -n 2p; for l in $D/runs/p3_campaign*_chain.log; do tail -n 6 $l | cut -c1-260; done; for d in $D/campaigns/campaign-2[1-8]; do echo "$d: $(ls $d/lightcurves 2>/dev/null | grep -c points) light curves, $(ls $d/search/observed 2>/dev/null | grep -c summary) searched"; done; du -sh $D/cache/mast 2>/dev/null;;
*) sed -n 2,3p $0;;
esac
