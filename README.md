[README.md](https://github.com/user-attachments/files/29736383/README.md)
# 基于 RDK X3 的多模态感知情感陪伴机器人 —— AI 呼吸之光

<div align="center">

**端云一体 · 多模态感知 · 主动关怀 · 隐私优先**

</div>

---

## 项目背景

针对现代社会中 **空巢老人情感孤独**、**青少年情绪管理缺失**、**智能陪伴设备交互冰冷** 三大痛点，本作品设计了一套端云一体的多模态智能情感陪伴机器人系统。系统以地瓜 RDK X3 为核心计算平台，搭载 USB 摄像头、麦克风阵列与 WS2812B 可编程 LED 灯带，通过端侧 NPU 轻量化 AI 模型实现毫秒级情绪识别，结合灯光反馈与屏幕表情，打造有温度的人机交互体验。

作品名称：**AI 呼吸之光** —— 让机器人拥有感知情绪的"呼吸"。

## 核心亮点

- 🧠 **全端侧推理，隐私优先**：人脸检测、表情识别、姿态估计、动作分类全部在 RDK X3 NPU 上完成，视频与音频数据不上传云端。
- 🎭 **四维感知融合**：表情识别（5 类情绪）+ 姿态动作识别（6 类动作）+ 语音助手状态（小智 wake/listening/thinking/speaking）+ 人体距离感应，融合驱动交互决策。
- 💡 **"呼吸之光"灯带反馈**：情绪映射为 WS2812B 颜色与呼吸频率，构建非侵入式的情感表达通道。
- 💬 **主动关怀引擎**：独立运行的关怀线程，在检测到摔倒、持续负面情绪或长时间无互动时，自动触发语音安慰、安抚或提醒。
- 📊 **局域网 + 云端看护**：手机 APP（Android WebView）与 Web PWA 双端看护界面，支持情绪/动作实时状态、关怀事件确认与机器人远程控制。
- 🔗 **小智语音助手 MCP 集成**：通过 MCP 协议桥接小智语音助手，让 LLM 对话能感知机器人状态并提供情感支持。

## 系统架构

```
┌──────────────────────────────────────────────────────────────────┐
│                         RDK X3 (端侧)                              │
│                                                                    │
│  ┌──────────┐  ┌───────────┐  ┌──────────────┐  ┌────────────┐  │
│  │ USB 摄像头 │  │ 麦克风阵列  │  │ 距离传感器     │  │ WS2812B 灯带│  │
│  └────┬─────┘  └─────┬─────┘  └──────┬───────┘  └─────┬──────┘  │
│       │              │              │                 │          │
│       ▼              ▼              ▼                 ▼          │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │                    robot_fusion_pipeline                     │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐  │  │
│  │  │ 表情识别 (NPU) │  │ 姿态识别 (BPU) │  │ 屏幕表情 (Lottie) │  │  │
│  │  │ angry/happy/   │  │ standing/     │  │ smile/sad/panic/  │  │  │
│  │  │ sad/surprised/ │  │ sitting/      │  │ investigate/...  │  │  │
│  │  │ neutral        │  │ falling/waving│  │                  │  │  │
│  │  └──────┬───────┘  └──────┬───────┘  └────────┬─────────┘  │  │
│  │         │                 │                    │            │  │
│  │         └─────────┬───────┘                    │            │  │
│  │                   ▼                            │            │  │
│  │            ┌──────────────┐                    │            │  │
│  │            │ FusionPolicy │────────────────────┘            │  │
│  │            │ (融合决策引擎)  │                                 │  │
│  │            └──────┬───────┘                                 │  │
│  │                   │                                         │  │
│  │    ┌──────────────┼──────────────┐                          │  │
│  │    ▼              ▼              ▼                          │  │
│  │ ┌────────┐  ┌──────────┐  ┌──────────────┐                  │  │
│  │ │ LED 驱动│  │屏幕表情播放│  │ 主动关怀引擎   │                  │  │
│  │ └────────┘  └──────────┘  └──────┬───────┘                  │  │
│  └──────────────────────────────────┼──────────────────────────┘  │
│                                     │ MCP Bridge                   │
│                                     ▼                              │
│                          ┌──────────────────┐                      │
│                          │ 小智语音助手 (年糕)  │                      │
│                          │ wake/listening/     │                      │
│                          │ thinking/speaking   │                      │
│                          └──────────────────┘                      │
│                                                                    │
│  状态文件: /tmp/rdk_robot_state.json                               │
│  事件文件: /tmp/rdk_robot_events.jsonl                             │
└────────────────────────────────┬─────────────────────────────────┘
                                 │ HTTP REST API
                                 ▼
┌──────────────────────────────────────────────────────────────────┐
│                    rdk-care-lan-gateway (局域网网关)                 │
│  GET  /api/v1/devices/{id}/state     ← 实时状态查询                 │
│  GET  /api/v1/devices/{id}/events    ← 关怀事件列表                 │
│  POST /api/v1/devices/{id}/commands  ← 远程控制 (屏幕表情/关怀策略)  │
│  GET  /api/v1/devices/{id}/camera    ← 摄像头预览代理                │
└────────────────────────────────┬─────────────────────────────────┘
                                 │ HTTP / WebSocket
                    ┌────────────┴────────────┐
                    ▼                         ▼
          ┌──────────────────┐    ┌──────────────────────┐
          │ rdk-care-android  │    │ rdk-care-cloud-web    │
          │ (Android WebView) │    │ (PWA 看护端)           │
          │ 手机看护 APP       │    │ 桌面/移动端 Web 看板    │
          └──────────────────┘    └──────────────────────┘
```

## 感知能力矩阵

### 表情识别（emotions_rdk）

| 类别 | 英文标签 | 置信度阈值 | 端侧模型 |
|------|---------|-----------|---------|
| 愤怒 | angry | ≥ 0.4 | ONNX → RKNN (NPU) |
| 高兴 | happy | ≥ 0.4 | ONNX → RKNN (NPU) |
| 悲伤 | sad | ≥ 0.4 | ONNX → RKNN (NPU) |
| 惊讶 | surprised | ≥ 0.4 | ONNX → RKNN (NPU) |
| 平静 | neutral | ≥ 0.4 | ONNX → RKNN (NPU) |

- 输入尺寸 64×64 灰度图，推理帧间隔 2，EMA 平滑系数 0.6
- 结合 Haar Cascade 人脸检测前置，无人脸时回退

### 姿态动作识别（pose_action_recognition）

| 动作 | 检测方式 | 典型触发条件 |
|------|---------|-------------|
| 🧍 站立 | 几何规则 | 身体角度 < 18°，髋高比 < 0.55 |
| 🪑 坐姿 | 几何规则 | 身体角度 < 35°，髋高比 > 0.7 |
| 🆘 摔倒 | 几何规则 | 身体角度 > 55°，宽高比 < 0.75（支持 BPU 硬件加速） |
| 🤚 摸头 | 几何规则 | 手-头距离 < 阈值，肘部弯曲 |
| 🫂 拥抱 | 几何规则 | 手臂交叉 + 手腕在躯干带内 |
| 👋 挥手 | 几何规则 | 腕部过肩 + 连续运动检测（10 帧窗口，5 帧一致） |

- 姿态估计支持 **BPU 加速模式**：`--pose-backend bpu --pose-model /path/to/model.bin`
- 动作识别包含时序平滑窗口（默认 10 帧）与防抖冷却（15 帧），摔倒锁定 5 帧

### 融合优先级（FusionPolicy）

系统设计了简洁稳健的演示优先级，防止屏幕表情闪烁：

1. **摔倒** → 最高优先级，触发 `panic` + LED 红色快闪
2. **小智对话状态** → listening/thinking/speaking 驱动 `investigate/ponder/smile`
3. **强表情信号** → 高置信度表情驱动对应屏幕表情，最小切间隔防抖
4. **主动关怀** → 持续伤心/愤怒/长时间沉默触发关怀事件

## 屏幕表情资源

机器人屏幕支持丰富的 Lottie/GIF 动画表情（[emote_assets/index.json](emotion_player/emote_assets/index.json)）：

| 类别 | 可用表情 |
|------|---------|
| 基础 | `static` `smile` `laugh` `sad` `angry` `shocked` |
| 交互 | `investigate` `ponder` `question` `shy` `mock` `snigger` |
| 紧急 | `panic` `cry` `sigh` |
| 休闲 | `leisure` `confident` `yummy` `music` `badminton` `asleep` `yawn` |
| 特殊 | `mute` `auto` |

## 主动关怀引擎（ProactiveCareEngine）

独立线程运行，持续监控 `/tmp/rdk_robot_state.json`，自动触发以下事件：

| 事件类型 | 触发条件 | 冷却时间 | 持续要求 |
|---------|---------|---------|---------|
| 🆘 摔倒检测 | 置信度 ≥ 85% | 8 秒 | 即时触发 |
| 😢 悲伤检测 | 置信度 ≥ 88%，边距 ≥ 0.28 | 10 分钟 | 连续 6 帧 (~3s) |
| 😠 愤怒检测 | 置信度 ≥ 88%，边距 ≥ 0.28 | 10 分钟 | 连续 6 帧 (~3s) |
| 😊 开心检测 | 置信度 ≥ 75%，边距 ≥ 0.34 | 10 分钟 | 连续 6 帧 (~3s) |
| 👋 挥手检测 | 动作分类结果 | 30 秒 | 配合举手锁存 |
| ⏰ 长时间沉默 | 无交互 | 5 分钟 | 持续检测 |

触发后写入 `/tmp/rdk_proactive_events.jsonl`，通过 MCP 桥接通知小智语音助手主动说话。

## 小智 MCP 集成

将 [mcp_config.robot_fusion.json](emotion_player/mcp_config.robot_fusion.json) 合并到小智配置中，即可让 LLM 感知机器人状态：

- `get_robot_status` — 获取当前情绪/动作/小智状态
- `set_xiaozhi_state` — 更新小智对话状态
- `get_competition_scene_summary` — 获取赛事场景摘要
- `get_user_emotional_support_hint` — 获取情感支持建议

推荐 Agent 提示词：**每次回复用户前优先调用 get_user_emotional_support_hint；如果提示 sad，先简短安慰再回答问题；不说生硬的检测描述。**

## 目录结构

```
AI呼吸之光/
├── emotion_player/                    # 融合流水线主模块
│   ├── robot_fusion_pipeline.py       # 主入口：串联感知→融合→反馈
│   ├── fusion_core.py                 # FusionPolicy 融合状态与决策
│   ├── proactive_care.py              # 主动关怀引擎
│   ├── emote_player.py                # Lottie/GIF 屏幕表情播放
│   ├── emote_bridge.py                # 表情事件桥接
│   ├── mcp_bridge.py                  # 小智 MCP 桥接
│   ├── robot_mcp_server.py            # MCP Server (stdio)
│   ├── camera_preview_server.py       # 摄像头预览 HTTP 服务
│   ├── config.py                      # 融合配置
│   ├── emote_assets/index.json        # 屏幕表情资源索引
│   ├── systemd/                       # 端侧服务自启动配置
│   │   ├── xiaozhi-rdk.service
│   │   ├── rdk-robot-fusion.service
│   │   └── rdk-robot-mcp.service
│   ├── install_autostart.sh           # 一键安装自启动
│   ├── robot_services.sh              # 统一服务管理脚本
│   └── utils/                         # 公共工具 (人脸检测/平滑器)
│
├── emotions_rdk/                      # 端侧表情识别模块
│   ├── rdk_inference.py               # NPU 推理主流程
│   ├── config.py                      # 5 类情绪 + 模型配置
│   └── utils/                         # 人脸检测 / 平滑器
│
├── pose_action_recognition/           # 姿态动作识别模块
│   └── src/
│       ├── pose_estimator_bpu.py      # BPU 加速姿态估计
│       ├── pose_estimator.py          # 通用姿态估计接口
│       ├── features.py                # 人体关键点几何特征提取
│       ├── geometric_classifier.py    # 6 类动作几何规则分类
│       ├── action_recognizer.py       # 动作识别＋时序平滑
│       ├── constants.py               # 动作标签与常量
│       └── visualizer.py              # 可视化调试工具
│
├── rdk-care-lan-gateway/              # 局域网关
│   ├── server.py                      # REST API 网关服务
│   ├── start.sh / stop.sh             # 启停脚本
│   └── tests/test_gateway.py          # 接口测试
│
├── rdk-care-cloud-web/                # Web PWA 看护端
│   ├── index.html                     # 看护端主页面
│   ├── app.js                         # 交互逻辑
│   ├── styles.css                     # 样式
│   ├── manifest.webmanifest           # PWA 配置
│   └── sw.js                          # Service Worker (离线缓存)
│
├── rdk-care-android/                  # Android 看护 APP
│   ├── AndroidManifest.xml
│   └── src/com/rdkcare/lan/MainActivity.java
│
└── systemd/
    └── rdk-care-lan-gateway.service   # 网关自启动配置
```

## 快速开始

### 环境要求

- 地瓜 RDK X3 开发板（已烧录系统镜像）
- USB 摄像头（UVC 协议兼容）
- USB 麦克风或 I2S 麦克风阵列
- WS2812B 可编程 LED 灯带
- 距离传感器（HC-SR04 或 VL53L0X）

### 1. 部署项目到 RDK X3

```bash
# 将项目文件夹拷贝到 RDK X3 的 /home/sunrise/ 目录
scp -r emotion_player emotions_rdk pose_action_recognition sunrise@<rdk-ip>:/home/sunrise/
```

### 2. 启动融合流水线

```bash
cd /home/sunrise/emotion_player
python3 robot_fusion_pipeline.py --fullscreen

# 调试模式
python3 robot_fusion_pipeline.py --debug-view

# BPU 加速姿态识别
python3 robot_fusion_pipeline.py --pose-backend bpu --pose-model /path/to/pose_model.bin
```

### 3. 启动局域网网关

```bash
cd /home/sunrise/rdk-care-lan-gateway
./start.sh
```

### 4. 访问看护端

- **Web PWA**：浏览器打开 `http://<rdk-ip>:8080`
- **Android APP**：编译 `rdk-care-android/` 并在手机上安装，自动加载局域网看护页面

### 5. 一键自启动

```bash
cd /home/sunrise/emotion_player
chmod +x install_autostart.sh && ./install_autostart.sh

# 管理所有服务
./robot_services.sh start|stop|restart|status|logs
```

## 技术栈

| 层级 | 技术选型 |
|------|---------|
| 端侧推理 | RKNN Toolkit (NPU), BPU SDK (姿态), ONNX → RKNN 模型转换 |
| 表情识别 | Keras/ONNX 轻量 CNN → RKNN, Haar Cascade 人脸检测 |
| 姿态估计 | MoveNet/BlazePose → BPU 加速, 几何规则分类器 |
| 语音助手 | 小智 (Xiaozhi), MCP over stdio, "年糕" 唤醒词 |
| 屏幕表情 | Lottie / GIF 动画渲染 |
| LED 控制 | rpi-ws281x, 情绪→颜色→呼吸频率映射 |
| 局域网通信 | HTTP REST API (Python http.server), JSON 状态文件 |
| Web 前端 | 原生 HTML/CSS/JS, Service Worker, PWA Manifest |
| Android | Java + WebView, 最小化原生封装 |
| 服务管理 | systemd (user-level), Shell 统一管理脚本 |

## 隐私与安全

- **全端侧推理**：人脸检测、表情识别、姿态估计均在 RDK X3 本地完成，**视频流与音频流不上传**。
- **结构化状态输出**：仅输出情绪标签、动作分类、置信度分数等结构化数据到状态文件。
- **局域网优先**：看护端通过局域网关访问，不依赖公网服务；云端对接为可选能力。
- **令牌鉴权**：Web 看护端的访问令牌仅保存在 `sessionStorage`，关闭标签页即失效。
- **MQTT 安全**：推荐 QoS 1 传输关怀事件与控制命令，命令包含唯一 ID + 有效期 + 执行回执。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。

---

<div align="center">
  <sub>Built with ❤️ on RDK X3 for better emotional well-being</sub>
</div>
