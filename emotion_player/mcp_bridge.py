#!/usr/bin/env python3
"""
WSS MCP Bridge for RDK Robot Fusion <-> Xiaozhi Cloud

Connects to Xiaozhi cloud as an MCP server over WebSocket,
exposing emotion/pose perception tools so the AI can see
and react to the user's face and body.

Tools:
  - get_user_emotional_support_hint: returns current emotion + action context
  - control_robot_display: changes the screen from natural language intent
  - set_xiaozhi_state: updates screen emote for dialog sync
  - set_screen_emote: directly sets a specific screen emote
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import sys
import time
from pathlib import Path

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [MCP] %(levelname)s: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("mcp_bridge")

MCP_ENDPOINT = "wss://api.xiaozhi.me/mcp/?token=eyJhbGciOiJFUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VySWQiOjk0Njc1NywiYWdlbnRJZCI6MTkxMTc0OCwiZW5kcG9pbnRJZCI6ImFnZW50XzE5MTE3NDgiLCJwdXJwb3NlIjoibWNwLWVuZHBvaW50IiwiaWF0IjoxNzgyODIxNDU2LCJleHAiOjE4MTQzNzkwNTZ9.87vTgtDy5vp-q0BZXtvl3jhNET87Au7WjMJeGu1_37cshSHupCzOr0L3SO--gNqpFbWc67c-WD39zhqLYdEcDQ"
STATE_FILE = Path("/tmp/rdk_robot_state.json")
FALLING_MIN_CONFIDENCE = 0.85
RECONNECT_DELAY = 5
SCREEN_OVERRIDE_TIMEOUT_SECONDS = 600
NATURAL_COMMAND_DEFAULT_SECONDS = 8

AVAILABLE_EMOTES = {
    "angry", "cry", "sad", "sigh", "investigate", "mute",
    "ponder", "question", "static", "asleep", "yawn",
    "smile", "laugh", "leisure", "confident", "yummy",
    "music", "badminton", "shy", "mock", "snigger",
    "panic", "shocked",
}

EMOTE_ALIASES = {
    "angry": ("angry", "生气", "愤怒", "恼火", "发火", "不爽"),
    "cry": ("cry", "哭", "大哭", "哭脸", "哭一下"),
    "sad": ("sad", "sad", "难过", "伤心", "悲伤", "低落", "不开心"),
    "sigh": ("sigh", "叹气", "叹息", "无奈"),
    "investigate": ("investigate", "打量", "观察", "看看", "看一下"),
    "mute": ("mute", "安静", "沉默", "闭嘴", "禁言"),
    "ponder": ("ponder", "思考", "想一想", "想想", "认真", "考虑"),
    "question": ("question", "疑惑", "困惑", "问号", "问题", "不懂"),
    "static": ("static", "静态", "待机", "普通", "正常", "平静"),
    "asleep": ("asleep", "睡觉", "睡着", "睡", "休眠", "睡眠"),
    "yawn": ("yawn", "打哈欠", "困", "犯困"),
    "smile": ("smile", "微笑", "笑脸", "笑一笑", "笑一下", "笑一个", "笑", "开心一点", "开心"),
    "laugh": ("laugh", "大笑", "笑哈哈", "哈哈", "高兴", "快乐"),
    "leisure": ("leisure", "悠闲", "放松", "休闲"),
    "confident": ("confident", "自信", "酷一点", "帅一点", "得意", "厉害"),
    "yummy": ("yummy", "好吃", "美味", "馋", "吃饭"),
    "music": ("music", "音乐", "唱歌", "听歌"),
    "badminton": ("badminton", "运动", "羽毛球", "打球"),
    "shy": ("shy", "害羞", "不好意思", "脸红", "可爱", "萌"),
    "mock": ("mock", "嘲讽", "嘲笑"),
    "snigger": ("snigger", "窃笑", "偷笑", "坏笑"),
    "panic": ("panic", "惊慌", "慌张", "害怕", "紧张"),
    "shocked": ("shocked", "震惊", "惊讶", "吃惊", "吓一跳"),
}

AUTO_ALIASES = ("自动", "恢复自动", "取消", "取消表情", "跟随", "默认", "auto", "clear", "reset")

DIALOG_STATE_EMOTE_POOLS = {
    "listening": ("investigate", "question", "smile"),
    "thinking": ("ponder", "question", "investigate"),
    "speaking": ("smile", "leisure", "confident", "snigger"),
    "comforting": ("sad", "sigh", "shy", "smile"),
    "cheering": ("laugh", "smile", "confident", "snigger"),
    "worried": ("question", "shocked", "panic"),
    "idle": ("static", "leisure"),
}

DIALOG_STATE_HOLD_SECONDS = {
    "listening": 12,
    "thinking": 15,
    "speaking": 25,
    "comforting": 30,
    "cheering": 22,
    "worried": 25,
}


def read_robot_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {}


def write_robot_state(data: dict) -> None:
    tmp = STATE_FILE.with_name(f"{STATE_FILE.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    try:
        st = STATE_FILE.stat()
        os.chown(tmp, st.st_uid, st.st_gid)
        os.chmod(tmp, st.st_mode & 0o777)
    except (FileNotFoundError, PermissionError, OSError):
        pass
    tmp.replace(STATE_FILE)


def _override_ts_for_duration(hold_seconds: int) -> float:
    hold_seconds = max(1, min(int(hold_seconds), SCREEN_OVERRIDE_TIMEOUT_SECONDS))
    return time.time() - (SCREEN_OVERRIDE_TIMEOUT_SECONDS - hold_seconds)


def _fresh_screen_override(data: dict) -> bool:
    override = data.get("screen_override") or {}
    name = str(override.get("name", "unknown"))
    ts = float(override.get("ts", 0.0) or 0.0)
    return bool(name and name != "unknown" and ts > 0 and (time.time() - ts) < SCREEN_OVERRIDE_TIMEOUT_SECONDS)


def _choose_dialog_emote(data: dict, state: str) -> str:
    pool = DIALOG_STATE_EMOTE_POOLS.get(state, ("static",))
    history = data.get("screen_scheduler") or {}
    last_emote = str(history.get("last_dialog_emote", ""))
    last_state = str(history.get("last_dialog_state", ""))
    candidates = [item for item in pool if item != last_emote]
    if not candidates:
        candidates = list(pool)

    # Keep calm states calmer, but still vary them enough to avoid a fixed face.
    if state == last_state and state in {"speaking", "thinking", "listening"}:
        return random.choice(candidates)
    return random.choice(candidates)


def apply_dialog_screen_emote(data: dict, state: str) -> None:
    if state == "idle":
        return
    if state not in DIALOG_STATE_EMOTE_POOLS:
        return

    # Do not overwrite a user-requested display override.
    if _fresh_screen_override(data) and data.get("screen_override_source") != "dialog_state":
        return

    emote = _choose_dialog_emote(data, state)
    hold_seconds = DIALOG_STATE_HOLD_SECONDS.get(state, 6)
    data["screen_override"] = {
        "name": emote,
        "confidence": 0.92,
        "ts": _override_ts_for_duration(hold_seconds),
    }
    data["screen_override_source"] = "dialog_state"
    data["screen_scheduler"] = {
        "last_dialog_state": state,
        "last_dialog_emote": emote,
        "last_dialog_ts": time.time(),
        "hold_seconds": hold_seconds,
    }


# -- Tools --

TOOLS = [
    {
        "name": "get_user_emotional_support_hint",
        "description": (
            "Call this BEFORE every reply to get the user's current face emotion "
            "and body action from the robot camera. Use the result to adapt your "
            "tone, wording, and screen expression. If the user asks about face "
            "expression, answer only from the face emotion field; never substitute "
            "body action/posture as a face-expression answer."
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "control_robot_display",
        "description": (
            "智能控制机器人显示屏。When the user asks in natural language to change "
            "the robot screen/expression, call this tool with the user's original "
            "request. Examples: '笑一个', '开心一点', '变成睡觉表情', '疑惑一下', "
            "'震惊一点', '恢复自动'. This tool understands Chinese intent and maps "
            "it to the available screen emotes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "instruction": {
                    "type": "string",
                    "description": "用户关于显示屏/表情的自然语言指令，例如：笑一个、睡觉、笑十秒、睡一分钟、恢复自动。",
                },
                "emote": {
                    "type": "string",
                    "description": "Optional exact emote name if already known.",
                    "enum": sorted(AVAILABLE_EMOTES),
                },
                "duration_seconds": {
                    "type": "number",
                    "description": (
                        "Optional duration to keep this screen override. "
                        "If omitted, parse from instruction or use a short natural-command hold."
                    ),
                    "minimum": 1,
                    "maximum": SCREEN_OVERRIDE_TIMEOUT_SECONDS,
                },
            },
            "required": ["instruction"],
        },
    },
    {
        "name": "set_xiaozhi_state",
        "description": (
            "Update the robot screen emote to match your dialog state. "
            "Call when your state changes. "
            "States: idle, listening, thinking, speaking, comforting, cheering, worried."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "enum": ["idle", "listening", "thinking", "speaking",
                             "comforting", "cheering", "worried"],
                }
            },
            "required": ["state"],
        },
    },
    {
        "name": "set_screen_emote",
        "description": (
            "Directly set the robot display expression. Use this when the user asks "
            "you to change the screen face/expression, or when you want a specific "
            "visual emote instead of a dialog state. If the user speaks Chinese "
            "naturally, prefer control_robot_display."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "emote": {
                    "type": "string",
                    "enum": sorted(AVAILABLE_EMOTES),
                },
                "duration_seconds": {
                    "type": "number",
                    "description": "Optional duration to keep this emote, max 600 seconds.",
                    "minimum": 1,
                    "maximum": SCREEN_OVERRIDE_TIMEOUT_SECONDS,
                }
            },
            "required": ["emote"],
        },
    },
]


def tool_get_hint() -> str:
    data = read_robot_state()
    emotion = data.get("emotion", {})
    action = data.get("action", {})
    vision = data.get("vision", {})

    emo_name = emotion.get("name", "unknown")
    emo_conf = float(emotion.get("confidence", 0.0))
    act_name = action.get("name", "unknown")
    act_conf = float(action.get("confidence", 0.0))

    # Freshness check
    ts = data.get("updated_at", 0)
    age = time.time() - ts if ts else 999
    stale = age > 10
    low_light = bool(vision.get("low_light", False))
    vision_ts = float(vision.get("ts", 0.0) or 0.0)
    vision_fresh = (time.time() - vision_ts) < 5.0 if vision_ts else False

    if vision_fresh and low_light:
        return "当前画面太暗，视觉表情/姿态数据不可靠。请不要根据摄像头判断用户情绪或动作，用自然、温和的方式回复即可。"

    hints_map = {
        "sad": "用户看起来有些难过。请先简短、真诚地安慰，可以说你在这里陪着他。屏幕表情建议用 comforting。",
        "angry": "用户看起来有些生气。请用平稳语气回应，先接住情绪，避免争辩。",
        "happy": "用户看起来心情不错。请用轻快、积极的语气回应，可以表达开心和鼓励。屏幕表情建议用 cheering。",
        "surprised": "用户看起来有些惊讶。请先确认发生了什么，用简短清晰的方式回应。",
        "neutral": "用户表情比较平静。请自然回应，保持简洁友好。",
    }

    action_hints = {
        "falling": "检测到用户可能摔倒了！请立刻表达关心，问他有没有受伤，语气要急切但温暖。屏幕表情建议用 worried。",
        "waving": "用户正在挥手打招呼，请热情回应。",
        "touching_head": "用户在摸头，可能在思考或困惑，可以用轻松的语气回应。",
        "hugging": "用户在做拥抱动作，请温馨回应。",
    }

    parts = []

    action_conf_ok = act_conf >= 0.5
    if act_name == "falling":
        action_conf_ok = act_conf >= FALLING_MIN_CONFIDENCE

    if not stale and emo_conf >= 0.45 and emo_name in hints_map:
        parts.append(
            f"表情: {emo_name}（{emo_conf:.0%}）。{hints_map[emo_name]}"
            "如果用户问“你能看见我的表情吗/我现在什么表情”，请优先回答这个表情结果。"
        )
    elif not stale:
        face_detected = bool(vision.get("face_detected", False))
        face_quality_ok = bool(vision.get("face_quality_ok", False))
        raw_name = str(vision.get("raw_emotion_label", "unknown"))
        raw_conf = float(vision.get("raw_emotion_confidence", 0.0) or 0.0)
        raw_margin_ok = bool(vision.get("raw_emotion_margin_ok", False))
        if face_detected and face_quality_ok and raw_conf >= 0.45 and raw_name in hints_map:
            parts.append(
                f"表情: {raw_name}（即时约 {raw_conf:.0%}）。{hints_map[raw_name]}"
                "这是当前画面的即时表情结果，不要求连续稳定；只有主动关怀触发才需要持续稳定。"
                "如果用户问“你能看见我的表情吗/我现在什么表情”，可以直接回答这个表情。"
            )
        elif face_detected:
            quality_text = "脸部画面质量足够" if face_quality_ok else "脸部画面质量不够稳定"
            margin_text = "分类差异足够" if raw_margin_ok else "分类差异不明显"
            parts.append(
                f"表情: 当前没有明确分类（检测到人脸，{quality_text}，{margin_text}，即时置信度约 {raw_conf:.0%}）。"
                "如果用户问表情，请如实说“我能看到你在镜头前，但现在看不清具体表情”，"
                "不要用站立/坐着等姿态来回答表情。"
            )
        else:
            parts.append(
                "表情: 当前没有检测到可靠人脸。"
                "如果用户问表情，请如实说现在看不清表情，不要用姿态来回答。"
            )

    if not stale and action_conf_ok and act_name in action_hints:
        parts.append(f"动作/姿态: {act_name}（{act_conf:.0%}）。{action_hints[act_name]}")

    if stale or not parts:
        return "当前没有可靠的表情/姿态数据，请用自然、温和的方式回复即可。"

    return " ".join(parts)


def tool_set_state(state: str) -> str:
    allowed = {"idle", "listening", "thinking", "speaking",
               "comforting", "cheering", "worried"}
    state = state.strip().lower()
    if state not in allowed:
        return json.dumps({"ok": False, "error": f"must be one of {sorted(allowed)}"})

    try:
        data = read_robot_state()
        data["xiaozhi"] = {"name": state, "confidence": 1.0, "ts": time.time()}
        apply_dialog_screen_emote(data, state)
        data["updated_at"] = time.time()
        write_robot_state(data)
        result = {"ok": True, "state": state}
        scheduler = data.get("screen_scheduler") or {}
        if scheduler.get("last_dialog_state") == state:
            result["screen_emote"] = scheduler.get("last_dialog_emote")
            result["duration_seconds"] = scheduler.get("hold_seconds")
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def clear_screen_override() -> str:
    try:
        data = read_robot_state()
        data["screen_override"] = {"name": "unknown", "confidence": 0.0, "ts": 0.0}
        data["screen_override_source"] = "auto"
        data["updated_at"] = time.time()
        write_robot_state(data)
        return json.dumps({"ok": True, "mode": "auto"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def resolve_emote_from_instruction(instruction: str) -> str | None:
    text = str(instruction or "").strip().lower()
    if not text:
        return None
    if text in AVAILABLE_EMOTES:
        return text
    if any(alias in text for alias in AUTO_ALIASES):
        return "auto"

    # Prefer longer aliases so "大笑" wins over "笑".
    pairs = []
    for emote, aliases in EMOTE_ALIASES.items():
        for alias in aliases:
            pairs.append((alias.lower(), emote))
    for alias, emote in sorted(pairs, key=lambda item: len(item[0]), reverse=True):
        if alias and alias in text:
            return emote
    return None


def _chinese_number_to_float(text: str) -> float | None:
    text = str(text or "").strip()
    if not text:
        return None
    if text == "半":
        return 0.5

    digits = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if text in digits:
        return float(digits[text])
    if text == "十":
        return 10.0
    if "十" in text:
        left, _, right = text.partition("十")
        tens = digits.get(left, 1) if left else 1
        ones = digits.get(right, 0) if right else 0
        return float(tens * 10 + ones)
    return None


def parse_duration_seconds(instruction: str) -> int | None:
    text = str(instruction or "").strip().lower()
    if not text:
        return None

    match = re.search(r"(\d+(?:\.\d+)?)\s*(秒钟|秒|分钟|分|小时)", text)
    value = None
    unit = ""
    if match:
        value = float(match.group(1))
        unit = match.group(2)
    else:
        match = re.search(r"([零一二两三四五六七八九十半]+)\s*(秒钟|秒|分钟|分|小时)", text)
        if match:
            value = _chinese_number_to_float(match.group(1))
            unit = match.group(2)

    if value is None:
        if "一会" in text or "一会儿" in text:
            return 60
        return None

    multiplier = 1
    if unit in {"分钟", "分"}:
        multiplier = 60
    elif unit == "小时":
        multiplier = 3600

    seconds = int(max(1, round(value * multiplier)))
    return min(seconds, SCREEN_OVERRIDE_TIMEOUT_SECONDS)


def _normalize_duration(duration_seconds, instruction: str = "", default_seconds: int = SCREEN_OVERRIDE_TIMEOUT_SECONDS) -> int:
    try:
        if duration_seconds not in (None, ""):
            seconds = int(float(duration_seconds))
        else:
            seconds = parse_duration_seconds(instruction) or default_seconds
    except (TypeError, ValueError):
        seconds = parse_duration_seconds(instruction) or default_seconds
    return max(1, min(seconds, SCREEN_OVERRIDE_TIMEOUT_SECONDS))


def tool_control_robot_display(instruction: str, emote: str = "", duration_seconds=None) -> str:
    chosen = (emote or "").strip().lower()
    if chosen and chosen not in AVAILABLE_EMOTES:
        chosen = ""
    if not chosen:
        chosen = resolve_emote_from_instruction(instruction)

    if chosen == "auto":
        return clear_screen_override()
    if not chosen:
        return json.dumps({
            "ok": False,
            "error": "unrecognized display instruction",
            "supported_emotes": sorted(AVAILABLE_EMOTES),
        }, ensure_ascii=False)

    hold_seconds = _normalize_duration(
        duration_seconds,
        instruction,
        default_seconds=NATURAL_COMMAND_DEFAULT_SECONDS,
    )
    result = json.loads(tool_set_screen_emote(chosen, hold_seconds))
    if result.get("ok"):
        result["instruction"] = instruction
        result["hint"] = f"screen override will auto-restore in {hold_seconds}s; say 恢复自动 to restore now"
    return json.dumps(result, ensure_ascii=False)


def tool_set_screen_emote(emote: str, duration_seconds=None) -> str:
    name = emote.strip().lower()
    if name not in AVAILABLE_EMOTES:
        return json.dumps({"ok": False, "error": f"must be one of {sorted(AVAILABLE_EMOTES)}"})

    try:
        hold_seconds = _normalize_duration(duration_seconds)
        # FusionPolicy treats overrides as fresh for a fixed 600s window.
        # Backdate ts so shorter requested durations expire naturally.
        ts = time.time() - (SCREEN_OVERRIDE_TIMEOUT_SECONDS - hold_seconds)
        data = read_robot_state()
        data["screen_override"] = {"name": name, "confidence": 1.0, "ts": ts}
        data["screen_override_source"] = "manual"
        data["updated_at"] = time.time()
        write_robot_state(data)
        return json.dumps({"ok": True, "screen_emote": name, "duration_seconds": hold_seconds})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def handle_tool_call(name: str, arguments: dict) -> str:
    if name == "get_user_emotional_support_hint":
        return tool_get_hint()
    elif name == "control_robot_display":
        return tool_control_robot_display(
            arguments.get("instruction", ""),
            arguments.get("emote", ""),
            arguments.get("duration_seconds"),
        )
    elif name == "set_xiaozhi_state":
        return tool_set_state(arguments.get("state", ""))
    elif name == "set_screen_emote":
        return tool_set_screen_emote(arguments.get("emote", ""), arguments.get("duration_seconds"))
    else:
        return json.dumps({"error": f"unknown tool: {name}"})


# -- MCP Protocol --

async def handle_connection(ws):
    """Handle one MCP session over WebSocket."""
    log.info("WSS connected, waiting for init...")

    async for raw in ws:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue

        method = msg.get("method", "")
        mid = msg.get("id")

        if method == "initialize":
            client_name = msg.get("params", {}).get("clientInfo", {}).get("name", "?")
            log.info("Received initialize from %s", client_name)
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "rdk-robot-fusion", "version": "2.0.0"},
                },
            }))

        elif method == "notifications/initialized":
            log.info("Client initialized, tools ready")

        elif method == "tools/list":
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"tools": TOOLS},
            }))
            log.info("Sent tools/list (%d tools)", len(TOOLS))

        elif method == "tools/call":
            params = msg.get("params", {})
            tool_name = params.get("name", "")
            arguments = params.get("arguments", {})
            log.info("tools/call: %s(%s)", tool_name, arguments)

            result_text = handle_tool_call(tool_name, arguments)
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "content": [{"type": "text", "text": result_text}],
                },
            }))
            log.info("tools/call result sent (%d chars)", len(result_text))

        elif method == "ping":
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {},
            }))

        else:
            log.info("Unhandled method: %s", method)
            if mid is not None:
                await ws.send(json.dumps({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }))


async def main():
    """Reconnect loop."""
    while True:
        try:
            async with websockets.connect(MCP_ENDPOINT) as ws:
                log.info("Connected to Xiaozhi MCP broker")
                await handle_connection(ws)
        except Exception as e:
            log.warning("Connection lost: %s -- reconnecting in %ds", e, RECONNECT_DELAY)
            await asyncio.sleep(RECONNECT_DELAY)


if __name__ == "__main__":
    asyncio.run(main())
