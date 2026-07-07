#!/usr/bin/env python3
"""Dependency-free LAN monitor for the RDK X3 / RDK 系列兼容 care robot.

The gateway serves the existing web UI and exposes read-only REST endpoints
backed by /tmp/rdk_robot_state.json. It deliberately does not write the shared
robot state file or execute control commands.
"""

from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import re
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse


DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
STATE_ROUTE = re.compile(r"^/api/v1/devices/([A-Za-z0-9._-]{1,64})/state$")
EVENTS_ROUTE = re.compile(r"^/api/v1/devices/([A-Za-z0-9._-]{1,64})/events$")
EVENT_ROUTE = re.compile(
    r"^/api/v1/devices/([A-Za-z0-9._-]{1,64})/events/([A-Za-z0-9._:-]{1,96})$"
)
COMMANDS_ROUTE = re.compile(r"^/api/v1/devices/([A-Za-z0-9._-]{1,64})/commands$")
ALLOWED_SCREEN_EMOTES = {
    "angry", "cry", "sad", "sigh",
    "investigate", "mute", "ponder", "question", "static",
    "asleep", "yawn",
    "smile", "laugh", "leisure", "confident", "yummy", "music", "badminton",
    "shy", "mock", "snigger",
    "panic", "shocked",
    "auto",
}
ALLOWED_DEMO_EVENTS = {
    "angry", "happy", "sad", "surprised", "neutral",
    "standing", "sitting", "falling", "touching_head", "hugging", "waving",
    "auto",
}

EVENT_PRESENTATION = {
    "fall_detected": (
        "疑似摔倒",
        "姿态结果达到摔倒观察阈值，请结合现场情况确认。",
    ),
    "sad_detected": (
        "可能出现低落情绪",
        "负面表情持续达到局域网展示阈值，请结合实际情况判断。",
    ),
    "angry_detected": (
        "可能出现激动情绪",
        "表情结果持续达到局域网展示阈值，请结合实际情况判断。",
    ),
    "happy_detected": (
        "持续愉快表情",
        "检测到较稳定的愉快表情。",
    ),
    "surprised_detected": (
        "持续惊讶表情",
        "检测到较稳定的惊讶表情。",
    ),
    "waving_detected": (
        "挥手互动",
        "姿态模块识别到挥手动作。",
    ),
    "long_silence": (
        "长时间没有互动",
        "主动关怀模块产生了长时间沉默事件。",
    ),
}

EVENT_PRESENTATION.update({
    "demo_happy": ("初赛演示：开心", "演示模式触发开心情绪闭环。"),
    "demo_sad": ("初赛演示：难过", "演示模式触发负面情绪关怀闭环。"),
    "demo_angry": ("初赛演示：生气", "演示模式触发情绪安抚闭环。"),
    "demo_surprised": ("初赛演示：惊讶", "演示模式触发惊讶情绪反馈。"),
    "demo_waving": ("初赛演示：挥手", "演示模式触发挥手互动闭环。"),
    "demo_hugging": ("初赛演示：拥抱", "演示模式触发拥抱互动表情。"),
    "demo_falling": ("初赛演示：摔倒", "演示模式触发摔倒关怀闭环。"),
})


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class LanRobotState:
    def __init__(
        self,
        state_file: Path,
        proactive_file: Path,
        device_id: str,
        control_file: Path = Path("/tmp/rdk_lan_screen_command.json"),
        demo_file: Path = Path("/tmp/rdk_demo_event_command.json"),
    ) -> None:
        if not DEVICE_ID_PATTERN.fullmatch(device_id):
            raise ValueError("invalid device ID")
        self.state_file = state_file
        self.proactive_file = proactive_file
        self.control_file = control_file
        self.demo_file = demo_file
        self.device_id = device_id
        self._lock = threading.RLock()
        self._events: list[dict[str, Any]] = []
        self._known_proactive: set[str] = set()
        self._active_counts: dict[str, int] = {}
        self._last_trigger: dict[str, float] = {}

    def _read_state_file(self) -> dict[str, Any]:
        last_error: Exception | None = None
        for _ in range(3):
            try:
                value = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(value, dict):
                    return value
                raise ValueError("state root is not an object")
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                time.sleep(0.01)
        raise RuntimeError(f"状态文件暂时不可读: {last_error}")

    def get_state(self) -> dict[str, Any]:
        state = self._read_state_file()
        now = time.time()
        with self._lock:
            self._observe_state(state, now)
            self._ingest_proactive_events()
        response = dict(state)
        response["_cloud"] = {
            "device_id": self.device_id,
            "online": True,
            "last_seen": state.get("updated_at_iso") or state.get("updated_at") or now,
        }
        response["_lan"] = {
            "read_only": False,
            "transport": "polling",
            "state_source": str(self.state_file),
            "camera_stream": "/camera/stream.mjpg",
            "capabilities": {
                "screen_emote": True,
                "demo_events": True,
                "camera_stream": True,
                "xiaozhi_wake": False,
                "privacy_mode": False,
            },
        }
        return response

    def _signal_fresh(self, signal: dict[str, Any], now: float) -> bool:
        timestamp = _float(signal.get("ts"))
        return bool(timestamp and 0 <= now - timestamp <= 5.0)

    def _observe_state(self, state: dict[str, Any], now: float) -> None:
        action = state.get("action") if isinstance(state.get("action"), dict) else {}
        emotion = state.get("emotion") if isinstance(state.get("emotion"), dict) else {}

        candidates = {
            "fall_detected": (
                action.get("name") == "falling"
                and _float(action.get("confidence")) >= 0.85
                and self._signal_fresh(action, now)
            ),
            "waving_detected": (
                action.get("name") == "waving"
                and _float(action.get("confidence")) >= 0.55
                and self._signal_fresh(action, now)
            ),
            "sad_detected": (
                emotion.get("name") == "sad"
                and _float(emotion.get("confidence")) >= 0.88
                and self._signal_fresh(emotion, now)
            ),
            "angry_detected": (
                emotion.get("name") == "angry"
                and _float(emotion.get("confidence")) >= 0.88
                and self._signal_fresh(emotion, now)
            ),
            "happy_detected": (
                emotion.get("name") == "happy"
                and _float(emotion.get("confidence")) >= 0.75
                and self._signal_fresh(emotion, now)
            ),
            "surprised_detected": (
                emotion.get("name") == "surprised"
                and _float(emotion.get("confidence")) >= 0.68
                and self._signal_fresh(emotion, now)
            ),
        }
        thresholds = {
            "fall_detected": 1,
            "waving_detected": 1,
            "sad_detected": 2,
            "angry_detected": 2,
            "happy_detected": 2,
            "surprised_detected": 2,
        }
        cooldowns = {
            "fall_detected": 30.0,
            "waving_detected": 30.0,
            "sad_detected": 600.0,
            "angry_detected": 600.0,
            "happy_detected": 600.0,
            "surprised_detected": 600.0,
        }

        for event_type, active in candidates.items():
            count = self._active_counts.get(event_type, 0)
            count = count + 1 if active else 0
            self._active_counts[event_type] = count
            if count != thresholds[event_type]:
                continue
            if now - self._last_trigger.get(event_type, 0.0) < cooldowns[event_type]:
                continue
            signal = action if event_type in {"fall_detected", "waving_detected"} else emotion
            self._append_event(
                event_type=event_type,
                confidence=_float(signal.get("confidence"), 1.0),
                occurred_at=now,
                source="lan_observer",
            )
            self._last_trigger[event_type] = now

    def _ingest_proactive_events(self) -> None:
        try:
            size = self.proactive_file.stat().st_size
            if size <= 0:
                return
            with self.proactive_file.open("rb") as stream:
                if size > 262_144:
                    stream.seek(size - 262_144)
                    stream.readline()
                raw_lines = stream.readlines()
        except OSError:
            return

        for raw_line in raw_lines:
            try:
                item = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(item, dict):
                continue
            event_type = str(item.get("event_type", ""))
            occurred_at = _float(item.get("ts"))
            identity = f"{event_type}:{occurred_at:.6f}"
            if not event_type or identity in self._known_proactive:
                continue
            self._known_proactive.add(identity)
            self._append_event(
                event_type=event_type,
                confidence=_float(item.get("confidence"), 1.0),
                occurred_at=occurred_at or time.time(),
                source="proactive_care",
                description=str(item.get("message", "")),
            )

    def _append_event(
        self,
        event_type: str,
        confidence: float,
        occurred_at: float,
        source: str,
        description: str = "",
    ) -> None:
        title, default_description = EVENT_PRESENTATION.get(
            event_type,
            ("机器人关怀事件", "机器人产生了一条关怀事件。"),
        )
        event = {
            "event_id": f"lan-{event_type}-{int(occurred_at * 1000)}",
            "device_id": self.device_id,
            "type": event_type,
            "title": title,
            "description": description or default_description,
            "confidence": max(0.0, min(1.0, confidence)),
            "status": "pending",
            "occurred_at": time.strftime(
                "%Y-%m-%dT%H:%M:%S%z",
                time.localtime(occurred_at),
            ),
            "payload": {"source": source},
        }
        self._events = [existing for existing in self._events if existing["event_id"] != event["event_id"]]
        self._events.insert(0, event)
        del self._events[100:]

    def list_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            self._ingest_proactive_events()
            return [dict(event) for event in self._events[: max(1, min(limit, 100))]]

    def resolve_event(self, event_id: str) -> dict[str, Any] | None:
        with self._lock:
            for event in self._events:
                if event["event_id"] == event_id:
                    event["status"] = "resolved"
                    return dict(event)
        return None

    def queue_screen_command(self, payload: dict[str, Any]) -> dict[str, Any]:
        command_type = str(payload.get("command_type", ""))
        parameters = payload.get("parameters")
        if not isinstance(parameters, dict):
            parameters = {}
        if command_type == "demo_event":
            return self.queue_demo_event(payload, parameters)
        if command_type == "screen_smile":
            emote = "smile"
            duration = 8
        elif command_type == "set_screen_emote":
            emote = str(parameters.get("emote", "")).strip().lower()
            duration = int(parameters.get("duration_seconds", 8) or 8)
        else:
            raise NotImplementedError("该局域网命令尚未接入融合流水线")

        if emote not in ALLOWED_SCREEN_EMOTES:
            raise ValueError(f"不支持的屏幕表情: {emote}")
        duration = 0 if emote == "auto" else max(1, min(duration, 300))
        now = time.time()
        command = {
            "command_id": str(payload.get("command_id") or f"lan-{time.time_ns()}"),
            "command_type": "set_screen_emote",
            "emote": emote,
            "duration_seconds": duration,
            "issued_at": now,
            "expires_at": now + 15.0,
        }
        temporary = self.control_file.with_name(
            f"{self.control_file.name}.{time.time_ns()}.tmp"
        )
        temporary.write_text(
            json.dumps(command, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(self.control_file)
        return {
            "command_id": command["command_id"],
            "device_id": self.device_id,
            "command_type": command["command_type"],
            "parameters": {"emote": emote, "duration_seconds": duration},
            "status": "queued",
            "issued_at": now,
        }

    def queue_demo_event(self, payload: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
        scenario = str(parameters.get("scenario", "")).strip().lower()
        if scenario not in ALLOWED_DEMO_EVENTS:
            raise ValueError(f"unsupported demo scenario: {scenario}")
        duration = int(parameters.get("duration_seconds", 8) or 8)
        duration = 0 if scenario == "auto" else max(2, min(duration, 60))
        now = time.time()
        command = {
            "command_id": str(payload.get("command_id") or f"demo-{time.time_ns()}"),
            "command_type": "demo_event",
            "scenario": scenario,
            "duration_seconds": duration,
            "issued_at": now,
            "expires_at": now + 15.0,
        }
        temporary = self.demo_file.with_name(
            f"{self.demo_file.name}.{time.time_ns()}.tmp"
        )
        temporary.write_text(
            json.dumps(command, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(self.demo_file)
        if scenario != "auto":
            self._append_event(
                event_type=f"demo_{scenario}",
                confidence=1.0,
                occurred_at=now,
                source="lan_demo",
                description=f"初赛演示模式已触发：{scenario}",
            )
        return {
            "command_id": command["command_id"],
            "device_id": self.device_id,
            "command_type": command["command_type"],
            "parameters": {"scenario": scenario, "duration_seconds": duration},
            "status": "queued",
            "issued_at": now,
        }


class LanGatewayServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        state: LanRobotState,
        web_root: Path,
        camera_port: int = 8090,
    ) -> None:
        self.robot_state = state
        self.web_root = web_root.resolve()
        self.camera_port = camera_port
        super().__init__(address, LanGatewayHandler)


class LanGatewayHandler(BaseHTTPRequestHandler):
    server: LanGatewayServer
    server_version = "RDKCareLAN/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} "
            f"{self.client_address[0]} {fmt % args}",
            flush=True,
        )

    def _json_response(
        self,
        status_code: int,
        payload: dict[str, Any] | list[dict[str, Any]],
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json(self, max_bytes: int = 16_384) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Content-Length 无效") from exc
        if length <= 0 or length > max_bytes:
            raise ValueError("请求体为空或过大")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON 根节点必须是对象")
        return value

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Allow", "GET, HEAD, PATCH, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/health":
            self._json_response(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "service": "rdk-care-lan-gateway",
                    "mode": "lan_control",
                },
            )
            return
        if path == "/camera/stream.mjpg":
            self._proxy_camera_stream()
            return
        if path == "/api/v1/devices":
            self._json_response(
                HTTPStatus.OK,
                [{"device_id": self.server.robot_state.device_id, "online": True}],
            )
            return

        state_match = STATE_ROUTE.fullmatch(path)
        if state_match:
            if state_match.group(1) != self.server.robot_state.device_id:
                self._json_response(HTTPStatus.NOT_FOUND, {"detail": "设备不存在"})
                return
            try:
                state = self.server.robot_state.get_state()
            except RuntimeError as exc:
                self._json_response(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"detail": str(exc)},
                )
                return
            self._json_response(HTTPStatus.OK, state)
            return

        events_match = EVENTS_ROUTE.fullmatch(path)
        if events_match:
            if events_match.group(1) != self.server.robot_state.device_id:
                self._json_response(HTTPStatus.NOT_FOUND, {"detail": "设备不存在"})
                return
            self._json_response(
                HTTPStatus.OK,
                self.server.robot_state.list_events(),
            )
            return

        if path.startswith("/api/"):
            self._json_response(HTTPStatus.NOT_FOUND, {"detail": "接口不存在"})
            return
        self._serve_static(path)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path
        match = EVENT_ROUTE.fullmatch(path)
        if not match or match.group(1) != self.server.robot_state.device_id:
            self._json_response(HTTPStatus.NOT_FOUND, {"detail": "事件不存在"})
            return
        try:
            payload = self._read_json()
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._json_response(HTTPStatus.BAD_REQUEST, {"detail": str(exc)})
            return
        if payload.get("status") != "resolved":
            self._json_response(
                HTTPStatus.BAD_REQUEST,
                {"detail": "局域网网关只允许将事件标记为 resolved"},
            )
            return
        event = self.server.robot_state.resolve_event(match.group(2))
        if event is None:
            self._json_response(HTTPStatus.NOT_FOUND, {"detail": "事件不存在"})
            return
        self._json_response(HTTPStatus.OK, event)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        match = COMMANDS_ROUTE.fullmatch(path)
        if not match or match.group(1) != self.server.robot_state.device_id:
            self._json_response(HTTPStatus.NOT_FOUND, {"detail": "接口不存在"})
            return
        try:
            payload = self._read_json()
            command = self.server.robot_state.queue_screen_command(payload)
        except NotImplementedError as exc:
            self._json_response(HTTPStatus.NOT_IMPLEMENTED, {"detail": str(exc)})
            return
        except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._json_response(HTTPStatus.BAD_REQUEST, {"detail": str(exc)})
            return
        self._json_response(HTTPStatus.ACCEPTED, command)

    def _proxy_camera_stream(self) -> None:
        connection = http.client.HTTPConnection(
            "127.0.0.1",
            self.server.camera_port,
            timeout=10,
        )
        response_started = False
        try:
            connection.request("GET", "/stream.mjpg")
            upstream = connection.getresponse()
            if upstream.status != HTTPStatus.OK:
                self._json_response(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"detail": "摄像头视频流尚未启动"},
                )
                return
            self.send_response(HTTPStatus.OK)
            self.send_header(
                "Content-Type",
                upstream.getheader(
                    "Content-Type",
                    "multipart/x-mixed-replace; boundary=frame",
                ),
            )
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            response_started = True
            if self.command == "HEAD":
                return
            while True:
                block = upstream.read(16_384)
                if not block:
                    break
                self.wfile.write(block)
                self.wfile.flush()
        except (OSError, http.client.HTTPException, BrokenPipeError, ConnectionResetError):
            if not response_started and not self.wfile.closed:
                try:
                    self._json_response(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"detail": "摄像头视频流不可用"},
                    )
                except (OSError, BrokenPipeError):
                    pass
        finally:
            connection.close()

    def _serve_static(self, request_path: str) -> None:
        relative = unquote(request_path).lstrip("/") or "index.html"
        candidate = (self.server.web_root / relative).resolve()
        try:
            candidate.relative_to(self.server.web_root)
        except ValueError:
            self._json_response(HTTPStatus.FORBIDDEN, {"detail": "路径越界"})
            return
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            candidate = self.server.web_root / "index.html"
            if not candidate.is_file():
                self._json_response(HTTPStatus.NOT_FOUND, {"detail": "网页文件不存在"})
                return

        content_type, _ = mimetypes.guess_type(candidate.name)
        body = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control",
            "no-cache" if candidate.suffix in {".html", ".js", ".webmanifest"} else "public, max-age=3600",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def create_server(
    host: str,
    port: int,
    state: LanRobotState,
    web_root: Path,
    camera_port: int = 8090,
) -> LanGatewayServer:
    if not web_root.is_dir():
        raise RuntimeError(f"网页目录不存在: {web_root}")
    return LanGatewayServer((host, port), state, web_root, camera_port)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RDK Care LAN gateway")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=4180)
    parser.add_argument("--device-id", default="rdk-x5-living-room")
    parser.add_argument("--state-file", type=Path, default=Path("/tmp/rdk_robot_state.json"))
    parser.add_argument(
        "--control-file",
        type=Path,
        default=Path("/tmp/rdk_lan_screen_command.json"),
    )
    parser.add_argument(
        "--demo-file",
        type=Path,
        default=Path("/tmp/rdk_demo_event_command.json"),
    )
    parser.add_argument("--camera-port", type=int, default=8090)
    parser.add_argument(
        "--proactive-file",
        type=Path,
        default=Path("/tmp/rdk_proactive_events.jsonl"),
    )
    parser.add_argument(
        "--web-dir",
        type=Path,
        default=Path("/home/sunrise/rdk-care-cloud-web"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    state = LanRobotState(
        args.state_file,
        args.proactive_file,
        args.device_id,
        args.control_file,
        args.demo_file,
    )
    server = create_server(
        args.host,
        args.port,
        state,
        args.web_dir,
        args.camera_port,
    )
    print(
        f"RDK Care LAN gateway: http://{args.host}:{args.port} "
        f"(device={args.device_id}, screen-control + camera proxy)",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
