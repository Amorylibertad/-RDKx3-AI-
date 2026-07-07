#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_DIR="$HOME/.config/systemd/user"

mkdir -p "$SERVICE_DIR"
cp "$SCRIPT_DIR/systemd/xiaozhi-rdk.service" "$SERVICE_DIR/"
cp "$SCRIPT_DIR/systemd/rdk-robot-fusion.service" "$SERVICE_DIR/"
cp "$SCRIPT_DIR/systemd/rdk-robot-mcp.service" "$SERVICE_DIR/"

chmod +x "$SCRIPT_DIR/start_robot_mcp_pipe.sh"
chmod +x "$SCRIPT_DIR/robot_services.sh"

systemctl --user daemon-reload
systemctl --user enable xiaozhi-rdk.service
systemctl --user enable rdk-robot-fusion.service
systemctl --user enable rdk-robot-mcp.service

if command -v loginctl >/dev/null 2>&1; then
  sudo loginctl enable-linger "$USER"
fi

echo "Autostart installed."
echo "Start now:"
echo "  systemctl --user start xiaozhi-rdk.service"
echo "  systemctl --user start rdk-robot-fusion.service"
echo "  systemctl --user start rdk-robot-mcp.service"
echo
echo "Logs:"
echo "  journalctl --user -u xiaozhi-rdk.service -f"
echo "  journalctl --user -u rdk-robot-fusion.service -f"
echo "  journalctl --user -u rdk-robot-mcp.service -f"
