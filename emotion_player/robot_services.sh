#!/usr/bin/env bash
set -euo pipefail

SERVICES=(
  xiaozhi-rdk.service
  rdk-robot-fusion.service
  rdk-robot-mcp.service
)

usage() {
  echo "Usage: $0 {start|stop|restart|status|logs|enable|disable|check}"
}

action="${1:-}"
if [[ -z "$action" ]]; then
  usage
  exit 1
fi

case "$action" in
  start|stop|restart|enable|disable)
    for service in "${SERVICES[@]}"; do
      systemctl --user "$action" "$service"
    done
    ;;
  status)
    for service in "${SERVICES[@]}"; do
      systemctl --user --no-pager --full status "$service" || true
    done
    ;;
  logs)
    journalctl --user -f \
      -u xiaozhi-rdk.service \
      -u rdk-robot-fusion.service \
      -u rdk-robot-mcp.service
    ;;
  check)
    echo "Services:"
    for service in "${SERVICES[@]}"; do
      systemctl --user is-enabled "$service" 2>/dev/null || true
      systemctl --user is-active "$service" 2>/dev/null || true
      echo "  $service"
    done
    echo
    echo "Runtime files:"
    ls -l /tmp/rdk_robot_state.json /tmp/rdk_robot_events.jsonl 2>/dev/null || true
    ;;
  *)
    usage
    exit 1
    ;;
esac
