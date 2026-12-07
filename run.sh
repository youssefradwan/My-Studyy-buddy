#!/usr/bin/env bash
# Launch Pomodoro Study Buddy cleanly in the background on Linux (X11).
# Usage:
#   ./run.sh          Start (or restart) the study buddy in the background
#   ./run.sh --stop   Stop any running study buddy instance

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="/tmp/study_buddy.pid"
LOG_FILE="/tmp/study_buddy.log"

stop_existing() {
    if [[ -f "$PID_FILE" ]]; then
        local old_pid
        old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [[ -n "$old_pid" ]] && kill -0 "$old_pid" 2>/dev/null; then
            kill "$old_pid" 2>/dev/null || true
            sleep 0.3
            if kill -0 "$old_pid" 2>/dev/null; then
                kill -9 "$old_pid" 2>/dev/null || true
            fi
        fi
        rm -f "$PID_FILE"
    fi
}

if [[ "${1:-}" == "--stop" ]]; then
    stop_existing
    echo "Pomodoro Study Buddy stopped."
    exit 0
fi

stop_existing

export DISPLAY="${DISPLAY:-:0}"
export QT_QPA_PLATFORM="xcb"

# Ensure sprites exist
if [[ ! -d "$SCRIPT_DIR/sprites" ]] || [[ -z "$(ls -A "$SCRIPT_DIR/sprites" 2>/dev/null)" ]]; then
    python3 "$SCRIPT_DIR/slice_sprites.py"
fi

nohup python3 "$SCRIPT_DIR/study_buddy.py" >"$LOG_FILE" 2>&1 < /dev/null &
BUDDY_PID=$!
echo "$BUDDY_PID" > "$PID_FILE"

sleep 0.6
if kill -0 "$BUDDY_PID" 2>/dev/null; then
    echo "Pomodoro Study Buddy started in background (PID: $BUDDY_PID)"
    echo "Left-click the buddy to open the Pomodoro HUD. Logs: $LOG_FILE"
    echo "Stop anytime with: $SCRIPT_DIR/run.sh --stop"
else
    echo "Failed to start Pomodoro Study Buddy. Log output:" >&2
    cat "$LOG_FILE" >&2
    rm -f "$PID_FILE"
    exit 1
fi
