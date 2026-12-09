#!/bin/bash
# The step runner of a detached chain: the log lines, the step markers and
# the retry on network failures. Sourced by scripts/p3_campaign_chain.sh
# (and by tests/unit/test_chain_steps.py, which kills a chain in a step).
#
# The caller sets:
#   main    the chain's log file (one line per event, marker lines
#           "### CHAIN START|DONE|FAILED")
#   steps   the directory of the step logs and markers
# and may define clear_stale (called before each attempt of a step).
#
# Resuming: a step is done when <steps>/<step>.done exists, and that file is
# written only after the step's command has ended with an accepted exit
# code. A chain stopped in the middle of a step (a server shut down, a
# killed process) therefore leaves no marker for it, and the next run of the
# same chain skips the steps that are done and runs that step again; the
# step itself continues from its own records (tables, decisions, manifest).

note() { echo "$(date -u +%FT%TZ) $*" >> "$main"; }

finish() {
    note "### CHAIN $1 $2"
    exit "$3"
}

# Whether a step's log ends in a transient network failure (MAST or AWS):
# HTTP 429/500/502/503/504, a dropped or reset connection, or a timeout. The
# calls themselves already retry for about 2 h (configs/runtime.toml [network]).
network_failure() {
    grep -v -i "warning" "$1" | tail -n 40 | grep -E -q \
        "HTTP (429|500|502|503|504)|(429|500|502|503|504) (Server|Client) Error|Bad Gateway|Service Unavailable|Gateway Time-?out|Internal Server Error|Too Many Requests|ConnectionError|ConnectionResetError|RemoteDisconnected|Connection aborted|Read timed out|ReadTimeout|ConnectTimeout|TimeoutError|Timeout limit of|no response from|RemoteServiceError"
}

# Chain-level retries of a step that failed on a network error, NET_WAIT_S apart.
NET_RETRIES=${NET_RETRIES:-3}
NET_WAIT_S=${NET_WAIT_S:-1800}

# run <step> <ok-codes> <command...>: run once, log, mark; stop the chain on
# an exit code not in <ok-codes> (comma-separated). A failure classified as a
# network failure is rerun after NET_WAIT_S, at most NET_RETRIES times (the
# step resumes its own work); each attempt's log is kept as <step>.log.<n>.
run() {
    local step=$1 ok=$2; shift 2
    if [ -f "$steps/$step.done" ]; then
        note "skip  $step (done earlier)"
        return 0
    fi
    local tries=0
    while :; do
        if declare -F clear_stale > /dev/null; then clear_stale; fi
        note "start $step: $*"
        local start; start=$(date +%s)
        "$@" > "$steps/$step.log" 2>&1
        local rc=$?
        local took=$(( $(date +%s) - start ))
        if [[ ",$ok," == *",$rc,"* ]]; then
            # The marker is written whole or not at all.
            echo "$rc" > "$steps/$step.done.partial" && mv "$steps/$step.done.partial" "$steps/$step.done"
            note "done  $step (exit $rc, ${took}s)"
            return 0
        fi
        if network_failure "$steps/$step.log" && [ "$tries" -lt "$NET_RETRIES" ]; then
            tries=$((tries + 1))
            cp "$steps/$step.log" "$steps/$step.log.$tries"
            note "network failure in $step (exit $rc, ${took}s): $(grep -v -i warning "$steps/$step.log" | grep -E -o "HTTP [0-9]{3}|[0-9]{3} (Server|Client) Error[^:]*|Bad Gateway|ConnectionError|ConnectionResetError|RemoteDisconnected|TimeoutError|Timeout limit of [0-9]+|no response from [^ ]*|RemoteServiceError" | tail -n 1); retry $tries of $NET_RETRIES in $((NET_WAIT_S / 60)) min (log kept as $step.log.$tries)"
            sleep "$NET_WAIT_S"
            continue
        fi
        note "FAILED $step (exit $rc, ${took}s); last lines:"
        grep -v -i "warning\|nanmedian\|nanquantile\|warn(" "$steps/$step.log" | tail -n 5 >> "$main"
        finish FAILED "at $step" "$rc"
    done
}
