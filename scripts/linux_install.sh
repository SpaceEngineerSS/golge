#!/bin/bash
# Install golge on a Linux host from an unpacked code archive (made by
# scripts/make_kit.sh): the machine's settings file, the locked Python
# environment, and the data that must travel with the code. It starts no
# campaign and no search. Safe to run again: nothing that exists is
# overwritten.
#
# usage: bash ~/golge/scripts/linux_install.sh [<data archive .tar.gz>]
#
# Settings file (${GOLGE_ENV_FILE:-~/.config/golge/env}), written once and
# read by every chain script (scripts/lib_platform.sh). To put the data
# directory elsewhere, set GOLGE_DATA_DIR before the first run of this
# script. GOLGE_ALLOW_BRANCH, when given to this script, is written too: it
# names the branch of an archive that is not of main, so that the watcher
# writes its reports from it (the operator's decision, visible in the file).
#
# The environment: uv sync --frozen --python 3.12 --python-preference only-managed.
# "only-managed" makes uv fetch its own Python 3.12 with its headers: a
# system python3.12 without Python.h cannot build ultranest (found on TIKE,
# 2026-12-09), and uv prefers the system interpreter unless told otherwise.
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/lib_platform.sh"
archive=${1:-}
env_file=${GOLGE_ENV_FILE:-$HOME/.config/golge/env}

echo "=== 1. settings: $env_file"
if [ -f "$env_file" ]; then
    echo "exists; left as it is"
else
    mkdir -p "$(dirname "$env_file")"
    {
        echo "# golge settings of this machine (scripts/lib_platform.sh), written $(date -u +%FT%TZ)"
        echo "GOLGE_DATA_DIR=${GOLGE_DATA_DIR:-$HOME/golge-data}"
        echo "GOLGE_VENV=$repo/.venv"
        echo "# One server at a time mounts this home directory: a lock of an earlier"
        echo "# server session is stale (golge.campaign.lock)."
        echo "GOLGE_SINGLE_SESSION=1"
        echo "# Campaigns run on their own here: no wait for the campaign before, no"
        echo "# start deadline of a night."
        echo "GOLGE_QUEUE_STANDALONE=1"
        echo "# Four workers while at least 8 GiB of the container's memory are free,"
        echo "# two below 3 GiB (configs/runtime.toml [campaign.night_mode])."
        echo "GOLGE_CHAIN_NIGHT=1"
        if [ -n "${GOLGE_ALLOW_BRANCH:-}" ]; then
            echo "# The code archive is of this branch, not of main; allowed by the operator."
            echo "GOLGE_ALLOW_BRANCH=$GOLGE_ALLOW_BRANCH"
        fi
    } > "$env_file"
fi
cat "$env_file"
golge_load_env
data=$(golge_data_dir) || exit 2
mkdir -p "$data"
echo "code: commit $(golge_commit "$repo") of branch $(golge_branch "$repo")"

echo "=== 2. environment (locked versions)"
if command -v uv > /dev/null 2>&1; then
    uv="uv"
elif python3 -m uv --version > /dev/null 2>&1; then
    uv="python3 -m uv"
elif python3 -m pip install --user --quiet uv && python3 -m uv --version > /dev/null 2>&1; then
    uv="python3 -m uv"
else
    echo "uv is not available and pip could not install it; nothing installed"
    exit 1
fi
(cd "$repo" && UV_PROJECT_ENVIRONMENT="$GOLGE_VENV" $uv sync --frozen --python 3.12 --python-preference only-managed) \
    > "$repo/install.log" 2>&1
rc=$?
echo "uv sync --frozen --python 3.12 --python-preference only-managed: exit $rc (log: $repo/install.log)"
if [ "$rc" -ne 0 ]; then
    tail -n 15 "$repo/install.log"
    exit "$rc"
fi
python=$(golge_python "$GOLGE_VENV")
"$python" -c "import sys, golge; print('python', sys.version.split()[0], '; golge from', golge.__file__)" || exit 1

echo "=== 3. data that travels with the code"
if [ -z "$archive" ]; then
    echo "no data archive given; skipped"
elif [ ! -f "$archive" ]; then
    echo "data archive not found: $archive"
    exit 1
else
    # --skip-old-files: a file that exists here (a decision made on this
    # machine since) is never overwritten by the archive's copy.
    tar -xzf "$archive" -C "$data" --skip-old-files || exit 1
    echo "unpacked into $data:"
    for part in campaigns/cotrend/bases campaigns/cotrend/gate_bases campaigns/cotrend/adopt known catalogs equivalence; do
        printf '  %-36s %s files\n' "$part" "$(find "$data/$part" -type f 2>/dev/null | wc -l)"
    done
fi

# The notebook needs no editing (the campaigns are asked for when its cell
# runs). Read-only, so that a keystroke in the open notebook is not saved
# over it (2026-12-11: an autosave did that); unpacking the code archive
# again restores the file in any case.
chmod a-w "$repo/notebooks/tike_run.ipynb" 2> /dev/null && echo "notebooks/tike_run.ipynb: read-only"

echo "=== 4. where things are"
echo "data directory: $data"
df -h "$data" | tail -n 1
echo "installed. Nothing was started."
