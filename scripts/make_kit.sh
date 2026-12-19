#!/bin/bash
# Make the kit for running golge on another machine: two archives.
#
#   golge-code.tar.gz   git archive of HEAD (no data, no .git) with the file
#                       ARCHIVE_COMMIT ("commit=", "short=", "branch=",
#                       "detached=") that
#                       the chain scripts read where there is no git
#                       checkout (scripts/lib_platform.sh).
#   golge-data.tar.gz   what must travel with the code, relative to the data
#                       directory: the adopted bases, the basis decisions
#                       and addenda, the reserved star lists, the selections
#                       of the campaigns already drawn, the pilot's veto
#                       intervals, the known-object tables, the small
#                       catalogues, and the reference package of the
#                       platform-equivalence check. Never: the sealed gate
#                       files, a lock, anything set aside under stages/.
#
# usage: bash scripts/make_kit.sh <output directory>
# The working tree must be clean: the archive is the commit it names.
# Nothing is deleted or changed in the data directory; an archive that
# exists in the output directory is replaced.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
golge_load_env
data=$(golge_data_dir)
out=${1:?usage: make_kit.sh <output directory>}
mkdir -p "$out"
out=$(cd "$out" && pwd)
if [ -n "$(git -C "$repo" status --porcelain)" ]; then
    echo "the working tree of $repo is not clean; commit first" >&2
    exit 1
fi
commit=$(git -C "$repo" rev-parse HEAD)
short=$(git -C "$repo" rev-parse --short HEAD)
branch=$(git -C "$repo" branch --show-current)
detached=no
if [ -z "$branch" ]; then
    # A detached checkout. The branch field must stay one name (the watcher
    # compares it with main): a branch whose tip is this commit, main first;
    # else a branch that contains it, main first; and detached=yes says so.
    # Local and remote-tracking branches count (a local main can lag
    # origin/main); the remote name is dropped, the detached HEAD is not a branch.
    detached=yes
    pick() {
        names=$(git -C "$repo" branch -a "$@" --format="%(refname)" \
            | sed -n -e "s#^refs/heads/##p" -e "s#^refs/remotes/[^/]*/##p" | grep -vx HEAD || true)
        if printf "%s\n" "$names" | grep -qx main; then echo main; else printf "%s\n" "$names" | sed -n 1p; fi
    }
    branch=$(pick --points-at HEAD)
    [ -n "$branch" ] || branch=$(pick --contains HEAD)
    if [ -z "$branch" ]; then
        echo "HEAD is on no local branch; check out a branch or make one" >&2
        exit 1
    fi
fi
stamp=$(date -u +%FT%TZ)
git -C "$repo" archive --format=tar.gz \
    --add-virtual-file="ARCHIVE_COMMIT:commit=$commit
short=$short
branch=$branch
detached=$detached
archived_utc=$stamp
" -o "$out/golge-code.tar.gz" HEAD
echo "code: $out/golge-code.tar.gz (commit $short of $branch, detached=$detached)"

# The data, by explicit path. Directories are listed file by file so that
# the exclusions are exact.
list="$out/golge-data.files.txt"
: > "$list"
cd "$data"
for dir in campaigns/cotrend/bases campaigns/cotrend/gate_bases campaigns/cotrend/adopt known \
    catalogs/tess_target_lists equivalence; do
    if [ -d "$dir" ]; then
        find "$dir" -type f ! -name run.lock ! -name '*.partial' ! -path '*/stages/*' ! -path '*/stale_locks/*' ! -path '*/logs/*' >> "$list"
    else
        echo "missing in the data directory: $dir" >&2
    fi
done
for file in campaigns/gate/pool.parquet campaigns/gate/selection.parquet \
    campaigns/injection/selection.parquet campaigns/pilot/selection.parquet \
    campaigns/benchmark/selection.parquet campaigns/pilot/veto_intervals.parquet \
    campaigns/campaign-1/selection.parquet campaigns/campaign-2/selection.parquet \
    campaigns/campaign-3/selection.parquet; do
    if [ -f "$file" ]; then echo "$file" >> "$list"; else echo "missing in the data directory: $file" >&2; fi
done
find catalogs -maxdepth 1 -type f -name 'claret2017_*' >> "$list"
# Guard: nothing sealed, no lock, nothing outside the named places.
if grep -E -q "gate_fold0_objects|campaigns/gate/fits|run\.lock|/stages/" "$list"; then
    echo "the list holds a file that must not travel; no data archive written" >&2
    exit 1
fi
sort -o "$list" "$list"
tar -czf "$out/golge-data.tar.gz" -T "$list"
echo "data: $out/golge-data.tar.gz ($(wc -l < "$list") files, $(du -h "$out/golge-data.tar.gz" | cut -f1)); list: $list"
printf 'golge kit\ncode: commit %s (%s) of branch %s\nmade: %s\n' "$commit" "$short" "$branch" "$stamp" > "$out/SURUM.txt"
