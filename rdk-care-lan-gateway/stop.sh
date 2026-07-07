#!/bin/sh
set -eu

BASE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PID_FILE="$BASE_DIR/gateway.pid"

if [ ! -f "$PID_FILE" ]; then
    echo "LAN gateway is not running"
    exit 0
fi

PID=$(cat "$PID_FILE")
if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
fi
rm -f "$PID_FILE"
echo "LAN gateway stopped"
