#!/usr/bin/env bash
# Show or hide the ycal popup, starting the daemon if needed.
set -u

dir="$(dirname "$(readlink -f "$0")")"
pid_file="${XDG_CACHE_HOME:-$HOME/.cache}/waybar-ycal/ycal.pid"

running_pid() {
    local pid
    pid=$(cat "$pid_file" 2>/dev/null) || return 1
    [[ $pid =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null || return 1
    # guard against a reused pid
    tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'popup\.py' || return 1
    echo "$pid"
}

if pid=$(running_pid); then
    kill -USR1 "$pid"
    exit 0
fi

if systemctl --user cat ycal.service >/dev/null 2>&1; then
    systemctl --user start ycal.service
    for _ in $(seq 30); do
        if pid=$(running_pid); then
            kill -USR1 "$pid"
            exit 0
        fi
        sleep 0.1
    done
    exit 1
fi

setsid -f python3 "$dir/popup.py" --show >/dev/null 2>&1
