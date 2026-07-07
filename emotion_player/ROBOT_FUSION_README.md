# RDK X3 / RDK 系列兼容 Robot Fusion

This entry fuses four competition modules without changing their original cores:

- Xiaozhi dialog state: idle, wake, listening, thinking, speaking, error
- Face emotion recognition: angry, happy, sad, surprised, neutral
- Pose action recognition: standing, falling, touching_head, hugging, waving
- Robot screen emotes: selected by `FusionPolicy`

## Run

Copy the project folders to the board so the paths match:

```bash
/home/sunrise/emotion_player
/home/sunrise/emotions_rdk
/home/sunrise/bpu-pose-action-recognition
```

Start the fused robot display:

```bash
cd /home/sunrise/emotion_player
python3 robot_fusion_pipeline.py --fullscreen
```

Useful development switches:

```bash
python3 robot_fusion_pipeline.py --debug-view
python3 robot_fusion_pipeline.py --no-pose
python3 robot_fusion_pipeline.py --no-emotion
python3 robot_fusion_pipeline.py --pose-backend bpu --pose-model /path/to/pose_model.bin
```

The latest state is written to:

```bash
/tmp/rdk_robot_state.json
/tmp/rdk_robot_events.jsonl
```

## Xiaozhi MCP

Merge `mcp_config.robot_fusion.json` into Xiaozhi's `mcp_config.json`, or add this server:

```json
{
  "mcpServers": {
    "rdk-robot-fusion": {
      "type": "stdio",
      "command": "python3",
      "args": ["/home/sunrise/emotion_player/robot_mcp_server.py"],
      "env": {
        "PYTHONPATH": "/home/sunrise/emotion_player"
      }
    }
  }
}
```

Start the MCP pipe with your Xiaozhi endpoint:

```bash
cd /home/sunrise/emotion_player
chmod +x start_robot_mcp_pipe.sh
export MCP_ENDPOINT='wss://api.xiaozhi.me/mcp/?token=YOUR_TOKEN'
./start_robot_mcp_pipe.sh
```

You can also pass the endpoint once:

```bash
./start_robot_mcp_pipe.sh 'wss://api.xiaozhi.me/mcp/?token=YOUR_TOKEN'
```

If `robot_fusion.env` already contains `MCP_ENDPOINT`, just run:

```bash
./start_robot_mcp_pipe.sh
```

Available tools:

- `get_robot_status`
- `set_xiaozhi_state`
- `get_competition_scene_summary`
- `get_user_emotional_support_hint`

Recommended Xiaozhi agent prompt:

```text
你连接了 RDK X3 / RDK 系列兼容 机器人感知 MCP。每次回复用户前，优先调用 get_user_emotional_support_hint。
如果提示用户 sad，要先简短安慰和陪伴，再继续回答用户问题；不要说“我检测到你很难过”这种生硬描述。
如果置信度不高，不要擅自判断用户情绪。
```

Recommended Xiaozhi state calls:

- Wake word detected: `set_xiaozhi_state("wake")`
- User is speaking: `set_xiaozhi_state("listening")`
- LLM is processing: `set_xiaozhi_state("thinking")`
- TTS playback: `set_xiaozhi_state("speaking")`
- Back to standby: `set_xiaozhi_state("idle")`

## Fusion Priority

The policy is intentionally simple and robust for live demos:

- Falling has the highest priority and switches to `panic`.
- Xiaozhi listening/thinking/speaking can drive `investigate`, `ponder`, and `smile`.
- Strong face emotions drive matching screen expressions.
- A minimum switch interval prevents flicker.

## Autostart

Install user-level systemd services for the whole robot stack:

- `xiaozhi-rdk.service`: Xiaozhi voice assistant with "年糕" wake word
- `rdk-robot-fusion.service`: camera perception + screen emotes
- `rdk-robot-mcp.service`: Xiaozhi MCP pipe

```bash
cd /home/sunrise/emotion_player
chmod +x install_autostart.sh
./install_autostart.sh
```

Manage all services together:

```bash
./robot_services.sh start
./robot_services.sh stop
./robot_services.sh restart
./robot_services.sh status
./robot_services.sh logs
```

Or start individually:

```bash
systemctl --user start xiaozhi-rdk.service
systemctl --user start rdk-robot-fusion.service
systemctl --user start rdk-robot-mcp.service
```

Check logs:

```bash
journalctl --user -u xiaozhi-rdk.service -f
journalctl --user -u rdk-robot-fusion.service -f
journalctl --user -u rdk-robot-mcp.service -f
```

Disable autostart:

```bash
./robot_services.sh disable
```
