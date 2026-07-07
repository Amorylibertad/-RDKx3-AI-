#!/bin/sh
set -eu

BASE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PID_FILE="$BASE_DIR/gateway.pid"

if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    if kill -0 "$PID" 2>/dev/null; then
        echo "LAN gateway already running (PID $PID)"
        exit 0
    fi
    rm -f "$PID_FILE"
fi

nohup python3 "$BASE_DIR/server.py" \
    --host 0.0.0.0 \
    --port 4180 \
    --device-id rdk-x5-living-room \
    --state-file /tmp/rdk_robot_state.json \
    --proactive-file /tmp/rdk_proactive_events.jsonl \
    --control-file /tmp/rdk_lan_screen_command.json \
    --camera-port 8090 \
    --web-dir /home/sunrise/rdk-care-cloud-web \
    >/dev/null 2>&1 &

PID=$!
echo "$PID" > "$PID_FILE"
sleep 1

if ! kill -0 "$PID" 2>/dev/null; then
    rm -f "$PID_FILE"
    echo "LAN gateway failed to start" >&2
    exit 1
fi

echo "LAN gateway started: PID $PID, http://0.0.0.0:4180"
