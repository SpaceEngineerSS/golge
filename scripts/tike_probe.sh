#!/bin/bash
# Probe of a Linux JupyterHub (TIKE at STScI) before any campaign is moved
# there: what the machine offers, whether the locked environment installs,
# whether the offline unit tests pass, how fast the campaign's indexed fetch
# is, and whether a detached job survives a closed browser. It runs no
# campaign step, reads no campaign data and publishes nothing; everything it
# writes is under one directory ($HOME/golge-probe unless GOLGE_PROBE_DIR is
# set), which can be removed afterwards.
#
# usage: bash golge/scripts/tike_probe.sh          the probe (about 20 to 45 min); starts the heartbeat at its end
#        bash golge/scripts/tike_probe.sh check    later: append what became of the heartbeat job
#        (bash golge/scripts/tike_probe.sh heartbeat  is the detached job itself)
#
# Report: $HOME/golge-probe/tike-probe-report.txt (one text file; the full
# logs of the install, the tests and the fetch are beside it).
set -u
repo=$(cd "$(dirname "$0")/.." && pwd)
work=${GOLGE_PROBE_DIR:-$HOME/golge-probe}
report="$work/tike-probe-report.txt"
beat="$work/heartbeat.txt"
BEAT_S=30          # seconds between heartbeat lines
BEAT_COUNT=60      # 60 lines: 30 minutes
mkdir -p "$work"

now() { date -u +%FT%TZ; }
say() { echo "$*" | tee -a "$report"; }
section() { say ""; say "=== $* ($(now)) ==="; }
# show <label> <command...>: run a short command, put its output in the report.
show() {
    local label=$1; shift
    say "--- $label"
    "$@" 2>&1 | head -n 40 | tee -a "$report"
}
have() { command -v "$1" > /dev/null 2>&1; }
# value <section> <key>: a string value of configs/endpoints.toml.
value() {
    awk -v s="[$1]" -v k="$2" '
        $0 == s { on = 1; next }
        /^\[/ { on = 0 }
        on && $1 == k { sub(/^[^"]*"/, ""); sub(/".*$/, ""); print; exit }
    ' "$repo/configs/endpoints.toml"
}

case "${1:-probe}" in
heartbeat)
    # The detached dummy job: one line every BEAT_S seconds, then DONE.
    echo "START $(now) pid $$ (every ${BEAT_S}s, $BEAT_COUNT lines)" > "$beat"
    for i in $(seq 1 "$BEAT_COUNT"); do
        sleep "$BEAT_S"
        echo "$i $(now)" >> "$beat"
    done
    echo "DONE $(now)" >> "$beat"
    exit 0
    ;;
check)
    section "HEARTBEAT CHECK"
    if [ ! -f "$beat" ]; then
        say "no heartbeat file: the probe has not started the job"
        exit 1
    fi
    say "first line: $(head -n 1 "$beat")"
    say "last line:  $(tail -n 1 "$beat")"
    say "lines written: $(grep -c '^[0-9]' "$beat") of $BEAT_COUNT"
    pid=$(cat "$work/heartbeat.pid" 2>/dev/null)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        say "the job (pid $pid) is still running"
    else
        say "the job (pid ${pid:-unknown}) is not running"
    fi
    if grep -q '^DONE' "$beat"; then
        say "RESULT: the detached job ran to its end"
    else
        say "RESULT: no DONE line; if the job is not running it was stopped after the last line above"
    fi
    # Largest gap between two heartbeat lines: a paused container shows here.
    say "largest gap between lines: $(grep '^[0-9]' "$beat" | awk '{print $2}' | while read -r t; do date -u -d "$t" +%s; done | awk 'NR > 1 && $1 - p > m { m = $1 - p } { p = $1 } END { print m + 0 }') s (expected $BEAT_S)"
    show "start of process 1 (a later time than the probe's start means the server was restarted)" ps -o lstart= -p 1
    show "uptime" uptime
    say "report: $report"
    exit 0
    ;;
probe) ;;
*)
    echo "usage: bash $0 [check]" >&2
    exit 2
    ;;
esac

: > "$report"
say "GOLGE probe of a Linux JupyterHub. Label: exploratory, validation incomplete."
say "started $(now); code at $repo; probe directory $work"

section "1. MACHINE"
show "kernel and distribution" uname -srm
[ -r /etc/os-release ] && show "os-release" grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
show "CPUs visible (nproc)" nproc
show "CPU model" grep -m 1 'model name' /proc/cpuinfo
show "CPU limit of the container (cgroup cpu.max: quota period; max = no limit)" cat /sys/fs/cgroup/cpu.max
show "memory (free -h)" free -h
show "memory limit of the container (cgroup memory.max, bytes)" cat /sys/fs/cgroup/memory.max
show "memory in use by the container (bytes)" cat /sys/fs/cgroup/memory.current
show "disk: home, probe directory, /tmp" df -h "$HOME" "$work" /tmp
show "file system of home" findmnt -T "$HOME"
if have quota; then show "quota" quota -s; else say "--- quota: no quota command"; fi
show "size of home now (60 s limit)" timeout 60 du -sh "$HOME"
show "write speed, 256 MiB to the probe directory" dd if=/dev/zero of="$work/ddtest.bin" bs=1M count=256 conv=fsync
rm -f "$work/ddtest.bin"
show "limits (ulimit -a)" bash -c 'ulimit -a'
say "--- container image: ${JUPYTER_IMAGE_SPEC:-${JUPYTER_IMAGE:-not stated in the environment}}"
show "python3" python3 --version
for tool in uv pip conda mamba micromamba git curl wget tmux screen nohup setsid nice ionice crontab systemctl gcc cc make; do
    if have "$tool"; then say "tool $tool: $(command -v "$tool")"; else say "tool $tool: not found"; fi
done
show "nice 19 allowed" nice -n 19 true
show "ionice idle class allowed" ionice -c 3 true

section "2. OUTBOUND NETWORK"
bucket=$(value aws bucket)
prefix=$(value aws hlsp_prefix)
mast=$(value mast doc)
say "URLs from configs/endpoints.toml: [aws] bucket = $bucket, [mast] doc = $mast"
if have curl; then
    show "AWS open data bucket, one listing request (HTTP status, seconds)" \
        curl -sS -m 60 -o /dev/null -w '%{http_code} %{time_total}\n' "$bucket/?list-type=2&max-keys=1&prefix=$prefix"
    show "MAST API page (HTTP status, seconds)" \
        curl -sS -m 60 -o /dev/null -w '%{http_code} %{time_total}\n' "$mast"
else
    say "no curl; the network is tested by pip and by the fetch below"
fi
mkdir -p "$work/piptest"
say "--- pip from its configured index: download one small package"
timeout 180 python3 -m pip download --no-deps --quiet --dest "$work/piptest" platformdirs > "$work/piptest.log" 2>&1
say "pip download exit status: $?; files: $(ls "$work/piptest" 2>/dev/null | tr '\n' ' ')"
tail -n 5 "$work/piptest.log" | tee -a "$report"
show "pip configuration" python3 -m pip config list

section "3. ENVIRONMENT (the locked versions, uv.lock)"
venv="$work/venv"
py="$venv/bin/python"
install_log="$work/install.log"
: > "$install_log"
uv=""
if have uv; then
    uv="uv"
elif python3 -m pip install --user --quiet uv >> "$install_log" 2>&1 && python3 -m uv --version > /dev/null 2>&1; then
    uv="python3 -m uv"
fi
installed="no"
if [ -n "$uv" ]; then
    say "uv: $($uv --version 2>&1)"
    start=$(date +%s)
    # The project needs Python 3.12 (pyproject.toml); uv fetches one if the image has none.
    # only-managed: uv's own Python, with headers (a system python3.12 without
    # Python.h could not build ultranest on TIKE, 2026-12-09).
    (cd "$repo" && UV_PROJECT_ENVIRONMENT="$venv" $uv sync --frozen --python 3.12 --python-preference only-managed) >> "$install_log" 2>&1
    rc=$?
    say "uv sync --frozen: exit $rc, $(( $(date +%s) - start )) s (full log: $install_log)"
    [ "$rc" -eq 0 ] && installed="locked versions (uv sync --frozen)"
else
    say "uv is not available and could not be installed with pip (see $install_log)"
fi
if [ "$installed" = "no" ]; then
    say "FALLBACK: pip, NOT the locked versions"
    python312=$(command -v python3.12 || true)
    if [ -z "$python312" ] && python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
        python312=$(command -v python3)
    fi
    if [ -n "$python312" ]; then
        start=$(date +%s)
        "$python312" -m venv "$venv" >> "$install_log" 2>&1 \
            && "$py" -m pip install --quiet -e "$repo" pytest hypothesis >> "$install_log" 2>&1
        rc=$?
        say "pip install -e: exit $rc, $(( $(date +%s) - start )) s"
        [ "$rc" -eq 0 ] && installed="UNLOCKED versions (pip install -e)"
    else
        say "no Python 3.12 on the image: nothing installed"
    fi
fi
say "environment: $installed"
say "--- lines of the install log that name an error or a build (at most 40)"
grep -n -i -E 'error|failed|building|could not|no matching|unsupported' "$install_log" | head -n 40 | tee -a "$report"
say "--- last lines of the install log"
tail -n 8 "$install_log" | tee -a "$report"
if [ -x "$py" ]; then
    show "python of the environment" "$py" --version
    say "--- import of every dependency (a failure names the package that does not work here)"
    "$py" - << 'EOF' 2>&1 | tee -a "$report"
import importlib

names = [
    "astropy", "astroquery", "batman", "duckdb", "dynesty", "juliet", "leo_vetter",
    "lightkurve", "matplotlib", "numpy", "pandas", "platformdirs", "psutil", "pyarrow",
    "pyvo", "requests", "scipy", "transitleastsquares", "typer", "wotan", "golge",
]
bad = 0
for name in names:
    try:
        module = importlib.import_module(name)
        print(f"ok      {name} {getattr(module, '__version__', '')}")
    except Exception as error:  # noqa: BLE001 - the report names whatever failed
        bad += 1
        print(f"FAILED  {name}: {type(error).__name__}: {str(error)[:200]}")
print(f"{bad} of {len(names)} imports failed")
EOF
fi

section "4. OFFLINE UNIT TESTS"
if [ -x "$py" ]; then
    start=$(date +%s)
    (cd "$repo" && timeout 3600 "$py" -m pytest -q -p no:cacheprovider) > "$work/tests.log" 2>&1
    rc=$?
    say "pytest (default selection: no network, no integration): exit $rc, $(( $(date +%s) - start )) s"
    say "(development machine: the same selection takes about 3 to 10 minutes)"
    say "--- last lines (full log: $work/tests.log)"
    tail -n 25 "$work/tests.log" | tee -a "$report"
else
    say "skipped: no environment"
fi

section "5. FAST FETCH, 20 CAMPAIGN-STYLE STARS"
if [ -x "$py" ]; then
    start=$(date +%s)
    (cd "$repo" && GOLGE_DATA_DIR="$work/data" timeout 3600 "$py" scripts/tike_probe_fetch.py \
        scripts/tike_probe_files.csv "$work/lightcurves") > "$work/fetch.log" 2>&1
    rc=$?
    say "fetch: exit $rc, $(( $(date +%s) - start )) s in all (full log: $work/fetch.log)"
    grep -v -i 'warning' "$work/fetch.log" | tail -n 22 | tee -a "$report"
    show "size of the probe's data directory" du -sh "$work/data" "$work/lightcurves"
else
    say "skipped: no environment"
fi

section "6. DETACHED JOB (30 minutes, a line every $BEAT_S s)"
if have setsid; then
    nohup setsid bash "$repo/scripts/tike_probe.sh" heartbeat > /dev/null 2>&1 < /dev/null &
else
    nohup bash "$repo/scripts/tike_probe.sh" heartbeat > /dev/null 2>&1 < /dev/null &
fi
started=$!
sleep 3
pid=$(pgrep -f "tike_probe.sh heartbeat" | head -n 1)
pid=${pid:-$started}
echo "$pid" > "$work/heartbeat.pid"
say "started with nohup$(have setsid && echo ' and setsid'): pid ${pid:-not found}; file $beat"
say "first line: $(head -n 1 "$beat" 2>/dev/null)"
say ""
say "NOW: close the browser tab (do not stop the server from the Hub menu)."
say "After 40 minutes or more, log in again, open a terminal and run:"
say "    bash $repo/scripts/tike_probe.sh check"
say "Then download $report"
say ""
say "probe finished $(now)"
