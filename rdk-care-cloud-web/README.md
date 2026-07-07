# 暖伴 · RDK Care Cloud Web

面向 RDK X3 / RDK 系列兼容 情感关怀机器人的响应式 Web/PWA MVP。

## 当前包含

- 看护概览：情绪、动作、关怀和云端状态。
- 关怀事件：筛选、确认与事件编号。
- 按需实时查看：隐私说明和 WebRTC 接入占位。
- 机器人控制：屏幕表情、关怀策略和命令回执。
- 设备与隐私：REST、WebSocket、设备 ID、会话令牌和数据授权配置。
- ESP32 小车区域明确标记为“待接入”，没有虚构控制功能。
- 桌面侧边栏和手机底部导航。
- PWA 清单与离线应用壳。

默认运行在“演示数据”模式，不会连接摄像头、RDK、云端或 ESP32。

## 本地运行

不要直接依赖 `file://` 打开，因为 PWA 和部分浏览器安全能力需要 HTTP。

使用任意静态服务器，例如：

```powershell
python -m http.server 4173 --directory .
```

然后访问：

```text
http://127.0.0.1:4173/
```

## 对接真实云端

进入“设备与隐私 → 云端接口”：

1. 填写设备 ID。
2. 填写 REST API 地址。
3. 填写 WebSocket 地址。
4. 填写云端管理员访问令牌。
5. 关闭“使用演示数据”。

访问令牌只保存在当前标签页的 `sessionStorage`，不会写入持久化配置；关闭标签页后需要重新填写。REST 请求使用：

```http
Authorization: Bearer <访问令牌>
```

网页预期的接口如下。

### 查询最新状态

```http
GET {apiBase}/devices/{deviceId}/state
```

示例响应：

```json
{
  "device_id": "rdk-x5-living-room",
  "online": true,
  "emotion": {
    "name": "neutral",
    "name_cn": "平静",
    "confidence": 0.86,
    "ts": 1783300000.0
  },
  "action": {
    "name": "sitting",
    "name_cn": "坐姿",
    "confidence": 0.91,
    "ts": 1783300000.0
  },
  "xiaozhi_state": "idle",
  "screen_emote": "smile",
  "updated_at": "2026-07-06T10:32:00+08:00"
}
```

### 实时状态

```text
WebSocket: {wsUrl}/{deviceId}
```

连接建立后，网页在 5 秒内发送 `{"type":"auth","token":"<访问令牌>"}` 完成鉴权；令牌不会放入 URL。后续每条服务端消息使用与状态查询相同的 JSON 结构。

### 查询和确认关怀事件

```http
GET   {apiBase}/devices/{deviceId}/events
PATCH {apiBase}/devices/{deviceId}/events/{eventId}
```

网页在真实云端模式下每 15 秒同步一次事件；确认操作会向 `PATCH` 接口提交 `{"status":"resolved"}`。

### 下发命令

```http
POST {apiBase}/devices/{deviceId}/commands
Content-Type: application/json
```

网页会发送：

```json
{
  "command_id": "UUID",
  "device_id": "rdk-x5-living-room",
  "command_type": "set_screen_emote",
  "parameters": {
    "emote": "smile",
    "duration_seconds": 8
  },
  "expires_at": "ISO-8601"
}
```

服务端应返回命令状态或设备执行回执。不要把设备证书、MQTT 密钥或长期云端令牌放进网页源码或 `localStorage`。

## 推荐的设备侧 MQTT Topic

```text
robot/{device_id}/state
robot/{device_id}/event
robot/{device_id}/command
robot/{device_id}/command_ack
robot/{device_id}/online
```

- 普通状态可使用 QoS 0。
- 关怀事件和控制命令使用 QoS 1。
- 所有命令必须包含唯一 ID、有效期和执行回执。
- App/Web 不应直接连接设备 MQTT Broker，应通过云端 API 鉴权和下发。

## 视频接入

页面没有伪造视频流。完成以下组件后再接入：

- RDK 视频发送端。
- WebRTC 信令服务。
- STUN/TURN。
- 用户鉴权和临时观看授权。
- 明确的开启提示与自动断开机制。

默认不持续上传、录制或保存家庭视频。
