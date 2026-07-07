# RDK X3-Based Multimodal Perception Emotional Companion Robot —— AI Breathing Light

<div align="center">

**Edge-Cloud Unified · Multimodal Perception · Proactive Care · Privacy First**

</div>

---

## Project Background

Targeting three major pain points in modern society — **emotional loneliness among the elderly living alone**, **lack of emotional regulation for adolescents**, and **cold, impersonal interactions in companion devices** — this project designs an edge-cloud unified multimodal intelligent emotional companion robot system. The system uses the D-Robotics RDK X3 as the core computing platform, equipped with a USB camera, microphone array, and WS2812B programmable LED strip. Through lightweight on-device NPU AI models, it achieves millisecond-level emotion recognition, combined with light feedback and on-screen facial expressions, to create a warm human-computer interaction experience.

Project Name: **AI Breathing Light** — giving robots the "breath" of emotional perception.

## Core Highlights

- 🧠 **Full On-Device Inference, Privacy First**: Face detection, expression recognition, pose estimation, and action classification all run on the RDK X3 NPU. Video and audio data are never uploaded to the cloud.
- 🎭 **Four-Dimensional Perceptual Fusion**: Expression recognition (5 emotion categories) + pose and action recognition (6 action types) + voice assistant state (Xiaozhi: wake/listening/thinking/speaking) + human distance sensing, fused to drive interaction decisions.
- 💡 **"Breathing Light" LED Feedback**: Emotions are mapped to WS2812B colors and breathing rhythms, creating a non-intrusive emotional expression channel.
- 💬 **Proactive Care Engine**: An independently running care thread that automatically triggers voice comfort, reassurance, or reminders when it detects a fall, sustained negative emotions, or prolonged inactivity.
- 📊 **LAN + Cloud Care Dashboard**: Dual-end care interfaces — Android WebView mobile app and Web PWA — supporting real-time emotion/action status, care event acknowledgment, and remote control of the robot.
- 🔗 **Xiaozhi Voice Assistant MCP Integration**: Bridges the Xiaozhi voice assistant via the MCP protocol, enabling LLM-based conversations to perceive robot state and provide emotional support.

## System Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                         RDK X3 (On-Device)                        │
│                                                                    │
│  ┌──────────┐  ┌───────────┐  ┌──────────────┐  ┌────────────┐  │
│  │ USB Camera│  │Mic Array   │  │ Distance Sensor│  │WS2812B Strip│  │
│  └────┬─────┘  └─────┬─────┘  └──────┬───────┘  └─────┬──────┘  │
│       │              │              │                 │          │
│       ▼              ▼              ▼                 ▼          │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │                    robot_fusion_pipeline                     │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐  │  │
│  │  │Expr Recog (NPU)│ │Pose Recog (BPU)│ │Screen Emotes     │  │  │
│  │  │ angry/happy/   │  │ standing/     │  │ (Lottie)         │  │  │
│  │  │ sad/surprised/ │  │ sitting/      │  │ smile/sad/panic/  │  │  │
│  │  │ neutral        │  │ falling/waving│  │ investigate/...  │  │  │
│  │  └──────┬───────┘  └──────┬───────┘  └────────┬─────────┘  │  │
│  │         │                 │                    │            │  │
│  │         └─────────┬───────┘                    │            │  │
│  │                   ▼                            │            │  │
│  │            ┌──────────────┐                    │            │  │
│  │            │ FusionPolicy │────────────────────┘            │  │
│  │            │(Fusion Engine)│                                 │  │
│  │            └──────┬───────┘                                 │  │
│  │                   │                                         │  │
│  │    ┌──────────────┼──────────────┐                          │  │
│  │    ▼              ▼              ▼                          │  │
│  │ ┌────────┐  ┌──────────┐  ┌──────────────┐                  │  │
│  │ │LED Driver│ │Emote Play │  │Proactive Care │                  │  │
│  │ └────────┘  └──────────┘  └──────┬───────┘                  │  │
│  └──────────────────────────────────┼──────────────────────────┘  │
│                                     │ MCP Bridge                   │
│                                     ▼                              │
│                          ┌──────────────────┐                      │
│                          │ Xiaozhi Assistant │                      │
│                          │ (Nian Gao)        │                      │
│                          │ wake/listening/     │                      │
│                          │ thinking/speaking   │                      │
│                          └──────────────────┘                      │
│                                                                    │
│  State file: /tmp/rdk_robot_state.json                             │
│  Event file: /tmp/rdk_robot_events.jsonl                           │
└────────────────────────────────┬─────────────────────────────────┘
                                  │ HTTP REST API
                                  ▼
┌──────────────────────────────────────────────────────────────────┐
│                    rdk-care-lan-gateway (LAN Gateway)               │
│  GET  /api/v1/devices/{id}/state     ← Real-time status query      │
│  GET  /api/v1/devices/{id}/events    ← Care event list             │
│  POST /api/v1/devices/{id}/commands  ← Remote control (emotes/care)│
│  GET  /api/v1/devices/{id}/camera    ← Camera preview proxy        │
└────────────────────────────────┬─────────────────────────────────┘
                                  │ HTTP / WebSocket
                     ┌────────────┴────────────┐
                     ▼                         ▼
           ┌──────────────────┐    ┌──────────────────────┐
           │ rdk-care-android  │    │ rdk-care-cloud-web    │
           │ (Android WebView) │    │ (PWA Care Dashboard)  │
           │ Mobile Care APP   │    │ Desktop/Mobile Web UI │
           └──────────────────┘    └──────────────────────┘
```

## Perception Capability Matrix

### Expression Recognition (emotions_rdk)

| Category | English Label | Confidence Threshold | On-Device Model |
|------|---------|-----------|---------|
| Angry | angry | ≥ 0.4 | ONNX → RKNN (NPU) |
| Happy | happy | ≥ 0.4 | ONNX → RKNN (NPU) |
| Sad | sad | ≥ 0.4 | ONNX → RKNN (NPU) |
| Surprised | surprised | ≥ 0.4 | ONNX → RKNN (NPU) |
| Neutral | neutral | ≥ 0.4 | ONNX → RKNN (NPU) |

- Input size: 64×64 grayscale, inference frame interval: 2, EMA smoothing coefficient: 0.6
- Combined with Haar Cascade face detection as a pre-filter; falls back when no face is detected

### Pose & Action Recognition (pose_action_recognition)

| Action | Detection Method | Typical Trigger Conditions |
|------|---------|-------------|
| 🧍 Standing | Geometric rules | Body angle < 18°, hip height ratio < 0.55 |
| 🪑 Sitting | Geometric rules | Body angle < 35°, hip height ratio > 0.7 |
| 🆘 Falling | Geometric rules | Body angle > 55°, aspect ratio < 0.75 (supports BPU hardware acceleration) |
| 🤚 Head Touch | Geometric rules | Hand-head distance < threshold, bent elbow |
| 🫂 Hugging | Geometric rules | Crossed arms + wrists within the torso band |
| 👋 Waving | Geometric rules | Wrist above shoulder + continuous motion detection (10-frame window, 5-frame consensus) |

- Pose estimation supports **BPU accelerated mode**: `--pose-backend bpu --pose-model /path/to/model.bin`
- Action recognition includes a temporal smoothing window (default 10 frames) and a debounce cooldown (15 frames), with fall locked for 5 frames

### Fusion Priority (FusionPolicy)

The system uses a clean, robust demo-priority scheme to prevent screen emote flickering:

1. **Fall** → Highest priority, triggers `panic` + LED rapid red flashing
2. **Xiaozhi Dialogue State** → listening/thinking/speaking drives `investigate/ponder/smile`
3. **Strong Expression Signal** → High-confidence expression drives the corresponding screen emote, with a minimum switch interval for debounce
4. **Proactive Care** → Sustained sadness/anger or prolonged silence triggers care events

## Screen Emote Assets

The robot screen supports a rich set of Lottie/GIF animated emotes ([emote_assets/index.json](emotion_player/emote_assets/index.json)):

| Category | Available Emotes |
|------|---------|
| Basic | `static` `smile` `laugh` `sad` `angry` `shocked` |
| Interactive | `investigate` `ponder` `question` `shy` `mock` `snigger` |
| Urgent | `panic` `cry` `sigh` |
| Leisure | `leisure` `confident` `yummy` `music` `badminton` `asleep` `yawn` |
| Special | `mute` `auto` |

## Proactive Care Engine (ProactiveCareEngine)

Runs on an independent thread, continuously monitoring `/tmp/rdk_robot_state.json` and automatically triggering the following events:

| Event Type | Trigger Condition | Cooldown | Persistence Requirement |
|---------|---------|---------|---------|
| 🆘 Fall Detected | Confidence ≥ 85% | 8 seconds | Immediate trigger |
| 😢 Sadness Detected | Confidence ≥ 88%, margin ≥ 0.28 | 10 minutes | 6 consecutive frames (~3s) |
| 😠 Anger Detected | Confidence ≥ 88%, margin ≥ 0.28 | 10 minutes | 6 consecutive frames (~3s) |
| 😊 Happiness Detected | Confidence ≥ 75%, margin ≥ 0.34 | 10 minutes | 6 consecutive frames (~3s) |
| 👋 Wave Detected | Action classification result | 30 seconds | Combined with hand-raising latch |
| ⏰ Prolonged Silence | No interaction | 5 minutes | Continuous monitoring |

After triggering, events are written to `/tmp/rdk_proactive_events.jsonl` and notified to the Xiaozhi voice assistant via the MCP bridge to proactively speak.


## Xiaozhi MCP Integration

Merge [mcp_config.robot_fusion.json](emotion_player/mcp_config.robot_fusion.json) into the Xiaozhi configuration to enable the LLM to perceive the robot's state:

- `get_robot_status` — Get current emotion/action/Xiaozhi state
- `set_xiaozhi_state` — Update Xiaozhi dialogue state
- `get_competition_scene_summary` — Get competition scene summary
- `get_user_emotional_support_hint` — Get emotional support suggestions

Recommended Agent prompt: **Before each reply to the user, prioritize calling `get_user_emotional_support_hint`; if it indicates `sad`, offer brief comfort before answering the question; avoid stiff detection descriptions.**

## Directory Structure

```
AI_Breathing_Light/
├── emotion_player/                    # Fusion pipeline main module
│   ├── robot_fusion_pipeline.py       # Main entry: perception → fusion → feedback
│   ├── fusion_core.py                 # FusionPolicy fusion state & decision
│   ├── proactive_care.py              # Proactive care engine
│   ├── emote_player.py                # Lottie/GIF screen emote player
│   ├── emote_bridge.py                # Emote event bridge
│   ├── mcp_bridge.py                  # Xiaozhi MCP bridge
│   ├── robot_mcp_server.py            # MCP Server (stdio)
│   ├── camera_preview_server.py       # Camera preview HTTP service
│   ├── config.py                      # Fusion configuration
│   ├── emote_assets/index.json        # Screen emote asset index
│   ├── systemd/                       # On-device service auto-start configs
│   │   ├── xiaozhi-rdk.service
│   │   ├── rdk-robot-fusion.service
│   │   └── rdk-robot-mcp.service
│   ├── install_autostart.sh           # One-click auto-start install
│   ├── robot_services.sh              # Unified service management script
│   └── utils/                         # Shared utilities (face detection/smoother)
│
├── emotions_rdk/                      # On-device expression recognition module
│   ├── rdk_inference.py               # NPU inference main flow
│   ├── config.py                      # 5 emotion categories + model config
│   └── utils/                         # Face detection / smoother
│
├── pose_action_recognition/           # Pose & action recognition module
│   └── src/
│       ├── pose_estimator_bpu.py      # BPU accelerated pose estimation
│       ├── pose_estimator.py          # General pose estimation interface
│       ├── features.py                # Human keypoint geometric feature extraction
│       ├── geometric_classifier.py    # 6 action types geometric rule classifier
│       ├── action_recognizer.py       # Action recognition + temporal smoothing
│       ├── constants.py               # Action labels & constants
│       └── visualizer.py              # Visualization debugging tool
│
├── rdk-care-lan-gateway/              # LAN gateway
│   ├── server.py                      # REST API gateway service
│   ├── start.sh / stop.sh             # Start/stop scripts
│   └── tests/test_gateway.py          # API tests
│
├── rdk-care-cloud-web/                # Web PWA care dashboard
│   ├── index.html                     # Care dashboard main page
│   ├── app.js                         # Interaction logic
│   ├── styles.css                     # Styles
│   ├── manifest.webmanifest           # PWA configuration
│   └── sw.js                          # Service Worker (offline cache)
│
├── rdk-care-android/                  # Android care APP
│   ├── AndroidManifest.xml
│   └── src/com/rdkcare/lan/MainActivity.java
│
└── systemd/
    └── rdk-care-lan-gateway.service   # Gateway auto-start config
```

## Quick Start

### Requirements

- D-Robotics RDK X3 development board (with system image flashed)
- USB camera (UVC protocol compatible)
- USB microphone or I2S microphone array
- WS2812B programmable LED strip
- Distance sensor (HC-SR04 or VL53L0X)

### 1. Deploy the project to RDK X3

```bash
# Copy the project folder to the /home/sunrise/ directory on RDK X3
scp -r emotion_player emotions_rdk pose_action_recognition sunrise@<rdk-ip>:/home/sunrise/
```

### 2. Start the fusion pipeline

```bash
cd /home/sunrise/emotion_player
python3 robot_fusion_pipeline.py --fullscreen

# Debug mode
python3 robot_fusion_pipeline.py --debug-view

# BPU accelerated pose recognition
python3 robot_fusion_pipeline.py --pose-backend bpu --pose-model /path/to/pose_model.bin
```

### 3. Start the LAN gateway

```bash
cd /home/sunrise/rdk-care-lan-gateway
./start.sh
```

### 4. Access the care dashboard

- **Web PWA**: Open `http://<rdk-ip>:8080` in a browser
- **Android APP**: Build `rdk-care-android/` and install on a phone; automatically loads the LAN care page

### 5. One-click auto-start

```bash
cd /home/sunrise/emotion_player
chmod +x install_autostart.sh && ./install_autostart.sh

# Manage all services
./robot_services.sh start|stop|restart|status|logs
```

## Tech Stack

| Layer | Technology Choices |
|------|---------|
| On-Device Inference | RKNN Toolkit (NPU), BPU SDK (pose), ONNX → RKNN model conversion |
| Expression Recognition | Keras/ONNX lightweight CNN → RKNN, Haar Cascade face detection |
| Pose Estimation | MoveNet/BlazePose → BPU acceleration, geometric rule classifier |
| Voice Assistant | Xiaozhi, MCP over stdio, "Nian Gao" wake word |
| Screen Emotes | Lottie / GIF animation rendering |
| LED Control | rpi-ws281x, emotion → color → breathing rate mapping |
| LAN Communication | HTTP REST API (Python http.server), JSON state files |
| Web Frontend | Vanilla HTML/CSS/JS, Service Worker, PWA Manifest |
| Android | Java + WebView, minimal native wrapper |
| Service Management | systemd (user-level), Shell unified management scripts |

## Privacy & Security

- **Full On-Device Inference**: Face detection, expression recognition, and pose estimation all run locally on the RDK X3. **Video and audio streams are never uploaded**.
- **Structured State Output**: Only structured data such as emotion labels, action classifications, and confidence scores are output to state files.
- **LAN First**: The care dashboard is accessed through the LAN gateway without depending on public internet services; cloud integration is an optional capability.
- **Token Authentication**: The Web dashboard's access token is stored only in `sessionStorage` and expires when the tab is closed.
- **MQTT Security**: QoS 1 is recommended for transmitting care events and control commands, with commands including a unique ID + validity period + execution receipt.

## License

This project is open source under the [MIT License](LICENSE).

---

<div align="center">
  <sub>Built with ❤️ on RDK X3 for better emotional well-being</sub>
</div>
