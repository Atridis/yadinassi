#!/bin/bash
set -euo pipefail
umask 077

[ "$#" -eq 1 ] && [[ "$1" =~ ^[0-9a-f]{32}$ ]] || exit 2
[ "$(id -u)" -eq 1000 ]
[ "$DISPLAY" = :99 ] && [ "$HOME" = /tmp/home ] && [ "$XDG_RUNTIME_DIR" = /tmp/runtime ]
root=/tmp/onec-smoke
mkdir -m 700 "$root" "$HOME" "$XDG_RUNTIME_DIR"
mkdir -m 1777 -p /tmp/.X11-unix
export XAUTHORITY="$root/xauth"
cookie=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
xauth -f "$XAUTHORITY" add "$DISPLAY" MIT-MAGIC-COOKIE-1 "$cookie" >/dev/null 2>&1
unset cookie
Xtigervnc "$DISPLAY" -geometry 1280x800 -depth 24 -rfbport -1 -nolisten tcp \
    -auth "$XAUTHORITY" > "$root/display.log" 2>&1 &
x_pid=$!
cleanup() {
    kill "$x_pid" 2>/dev/null || true
    wait "$x_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ready=false
for attempt in {1..40}; do
    kill -0 "$x_pid"
    if timeout 2s xdpyinfo -display "$DISPLAY" >/dev/null 2>&1; then
        ready=true
        break
    fi
    sleep 0.25
done
[ "$ready" = true ]
timeout --signal=TERM --kill-after=10s 900s dbus-run-session -- \
    python3 -B /smoke/light-observation/observe_runtime.py "$1"
