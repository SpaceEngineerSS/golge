#!/bin/bash
# Run one golge command detached from any interactive session, with its own
# log and a final marker line.
#
# usage: scripts/run_step.sh <name> <golge args...>
#
# The log is <data>/runs/<name>.log (data = GOLGE_DATA_DIR, or the default
# %LOCALAPPDATA%\golge\Cache). Its first line is "### START <name> ..." and its
# last line "### DONE <name> ..." or "### FAILED <name> ...", with the exit
# code and elapsed seconds.
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
data=${GOLGE_DATA_DIR:-$(cygpath -u "$LOCALAPPDATA")/golge/Cache}
mkdir -p "$data/runs"
name=$1; shift
log="$data/runs/$name.log"
cd "$repo" || exit 1
start=$(date +%s)
echo "### START $name golge $* $(date -u +%FT%TZ)" > "$log"
uv run --no-sync golge --log-level WARNING "$@" >> "$log" 2>&1
rc=$?
if [ $rc -eq 0 ]; then mark=DONE; else mark=FAILED; fi
echo "### $mark $name exit=$rc elapsed=$(( $(date +%s) - start ))s $(date -u +%FT%TZ)" >> "$log"
exit $rc
