#!/bin/bash
# Platform layer of the detached campaign chains: everything that differs
# between the development machine (Windows, Git Bash) and a Linux host (a
# JupyterHub server) is here, so the chain and the watcher hold no platform
# test of their own. Sourced, never run.
#
# Settings of a machine are read from an environment file when it exists
# (GOLGE_ENV_FILE, default ~/.config/golge/env; plain NAME=value lines):
#   GOLGE_DATA_DIR         the data directory (required outside Windows)
#   GOLGE_VENV             the Python environment (default <code>/.venv)
#   GOLGE_SINGLE_SESSION   1: one session at a time uses the data directory,
#                          so a lock of an earlier session on another host
#                          name is stale (golge.campaign.lock)
#   GOLGE_CHAIN_NIGHT      1: night mode (4 workers while memory allows)
#   GOLGE_QUEUE_STANDALONE 1: this machine runs campaigns on their own (no
#                          wait for the campaign before, no start deadline)
# On the development machine the file does not exist and nothing changes.

golge_windows() {
    case "$(uname -s)" in
        MINGW* | MSYS* | CYGWIN*) return 0 ;;
        *) return 1 ;;
    esac
}

golge_load_env() {
    local file=${GOLGE_ENV_FILE:-$HOME/.config/golge/env}
    if [ -r "$file" ]; then
        set -a
        # shellcheck disable=SC1090
        . "$file"
        set +a
    fi
}

# golge_data_dir: print the data directory. GOLGE_DATA_DIR when set; on
# Windows otherwise the platform cache directory the Python side uses;
# elsewhere it must be set (no guess on a host with several disks).
golge_data_dir() {
    if [ -n "${GOLGE_DATA_DIR:-}" ]; then
        printf '%s\n' "$GOLGE_DATA_DIR"
    elif golge_windows; then
        printf '%s\n' "$(cygpath -u "$LOCALAPPDATA")/golge/Cache"
    else
        echo "GOLGE_DATA_DIR is not set (set it in ${GOLGE_ENV_FILE:-$HOME/.config/golge/env})" >&2
        return 1
    fi
}

# golge_native <path>: the path as a native program (Python) takes it.
golge_native() {
    if golge_windows; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}

# golge_python <venv>: the interpreter of a virtual environment.
golge_python() {
    if [ -x "$1/Scripts/python.exe" ]; then
        printf '%s\n' "$1/Scripts/python.exe"
    else
        printf '%s\n' "$1/bin/python"
    fi
}

# golge_pid: the process number of this shell as the system's tools show it.
golge_pid() {
    if golge_windows; then cat "/proc/$$/winpid"; else echo "$$"; fi
}

# golge_idle: put this shell, and so every process it starts, at the lowest
# CPU and I/O priority. Never fatal: a host may forbid it.
golge_idle() {
    if golge_windows; then
        powershell.exe -NoProfile -Command "(Get-Process -Id $(golge_pid)).PriorityClass = 'Idle'" > /dev/null 2>&1
    else
        renice -n 19 -p "$$" > /dev/null 2>&1
        ionice -c 3 -p "$$" > /dev/null 2>&1
    fi
    return 0
}

# The code's commit and branch: from git in a checkout, else from the file
# ARCHIVE_COMMIT that scripts/make_kit.sh puts into an archive (lines
# "commit=<sha>", "short=<sha>", "branch=<name>", and "detached=yes|no" from
# kits made after 2026-12-19; a detached kit names a branch holding its commit).
golge_commit() {
    if [ -e "$1/.git" ]; then
        git -C "$1" rev-parse --short HEAD
    elif [ -r "$1/ARCHIVE_COMMIT" ]; then
        sed -n 's/^short=//p' "$1/ARCHIVE_COMMIT"
    else
        echo "$1 is neither a git checkout nor an archive with ARCHIVE_COMMIT" >&2
        return 1
    fi
}

golge_branch() {
    if [ -e "$1/.git" ]; then
        git -C "$1" branch --show-current
    elif [ -r "$1/ARCHIVE_COMMIT" ]; then
        sed -n 's/^branch=//p' "$1/ARCHIVE_COMMIT"
    else
        return 1
    fi
}

# golge_freeze <code> <data>: make the frozen copy <data>/code/<commit> if it
# does not exist and print its path. From git archive in a checkout; from the
# unpacked archive itself otherwise (without its environment). The copy
# is made under a .partial name and renamed when it is complete.
golge_freeze() {
    local repo=$1 data=$2 commit snap
    commit=$(golge_commit "$repo") || return 1
    [ -n "$commit" ] || { echo "empty commit for $repo" >&2; return 1; }
    snap="$data/code/$commit"
    if [ ! -d "$snap" ]; then
        # A name of its own per attempt: nothing is ever removed here, and an
        # interrupted attempt leaves a directory no one reads.
        local partial="$snap.partial.$$"
        mkdir -p "$partial" || return 1
        if [ -e "$repo/.git" ]; then
            git -C "$repo" archive HEAD | tar -x -C "$partial" || return 1
        else
            (cd "$repo" && tar -c --exclude=./.venv --exclude=./.git .) | tar -x -C "$partial" || return 1
        fi
        mv "$partial" "$snap" || return 1
    fi
    printf '%s\n' "$snap"
}

# golge_detach <code> <command>: start <command> (a bash command line, run in
# <code>) outside this session, so that it outlives the terminal. Windows: a
# process created through WMI (outside the session's job; it does not
# inherit this environment, so settings go into the command). Elsewhere:
# nohup and setsid, which inherit it.
golge_detach() {
    local repo=$1 command=$2
    if golge_windows; then
        # The whole command line is built here and handed over in one
        # variable, so PowerShell parses no quote of it.
        GOLGE_L_LINE="\"$(cygpath -w /)\\bin\\bash.exe\" -lc \"cd '$(cygpath -u "$repo")' && $command\"" \
            GOLGE_L_DIR="$(cygpath -w "$repo")" \
            powershell.exe -NoProfile -Command '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $env:GOLGE_L_LINE; CurrentDirectory = $env:GOLGE_L_DIR }; Write-Output ("launched: return {0}, pid {1}" -f $r.ReturnValue, $r.ProcessId)'
    else
        (
            cd "$repo" || exit 1
            if command -v setsid > /dev/null 2>&1; then
                nohup setsid bash -c "$command" > /dev/null 2>&1 < /dev/null &
            else
                nohup bash -c "$command" > /dev/null 2>&1 < /dev/null &
            fi
            echo "launched: pid $!"
        )
    fi
}

# golge_processes <pattern>: the running processes whose command line
# matches, one "pid command" line each (this shell and its helpers excluded).
golge_processes() {
    if golge_windows; then
        GOLGE_P="$1" powershell.exe -NoProfile -Command 'Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match $env:GOLGE_P -and $_.Name -ne "powershell.exe" } | ForEach-Object { "{0} {1}" -f $_.ProcessId, $_.CommandLine.Substring(0, [Math]::Min(160, $_.CommandLine.Length)) }' | tr -d '\r'
    else
        pgrep -af -- "$1" | grep -v "pgrep" || true
    fi
}
