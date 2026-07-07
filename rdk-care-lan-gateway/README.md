# RDK Care LAN Gateway

这是一个不依赖第三方 Python 包的局域网展示网关。

## 边界

- 只读取 `/tmp/rdk_robot_state.json`。
- 只观察 `/tmp/rdk_proactive_events.jsonl`，不清空、不消费。
- 不扫描持续增长的 `/tmp/rdk_robot_events.jsonl`。
- 不修改视觉、语音、融合或系统配置。
- 第一版不执行控制命令，网页控制按钮会禁用。
- 局域网事件确认只保存在内存中，网关重启后清空。

## RDK 上运行

```bash
cd /home/sunrise/rdk-care-lan-gateway
./start.sh
```

同一网络的电脑或手机访问：

```text
http://192.168.127.10:4180
```

停止：

```bash
cd /home/sunrise/rdk-care-lan-gateway
./stop.sh
```

网关不提供 HTTPS 和用户认证，只应在可信局域网中使用，不要映射到公网。
