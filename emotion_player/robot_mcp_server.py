#!/usr/bin/env python3
"""MCP tools for Xiaozhi to interact with the fused robot state.
Slimmed: only essential tools for voice-emotion-screen fusion.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fusion_core import StateStore


def parse_args():
    parser = argparse.ArgumentParser(description="RDK robot fusion MCP server")
    parser.add_argument("--state-file", default="/tmp/rdk_robot_state.json")
    parser.add_argument("--event-file", default="/tmp/rdk_robot_events.jsonl")
    return parser.parse_args()


args = parse_args()
store = StateStore(Path(args.state_file), Path(args.event_file))

try:
    from mcp.server.fastmcp import FastMCP
except Exception as exc:
    raise SystemExit(
        "mcp is not installed. Run this inside the xiaozhi venv or install mcp."
    ) from exc

mcp = FastMCP("rdk-robot-fusion")


@mcp.tool()
def get_robot_status() -> str:
    """Return the latest fused robot perception and selected screen emote."""
    return json.dumps(store.read(), ensure_ascii=False)


@mcp.tool()
def set_xiaozhi_state(state: str) -> str:
    """Update Xiaozhi dialog state for screen emote sync.
    States: idle, wake, listening, thinking, speaking, error, comforting, cheering, worried."""
    allowed = {"idle", "wake", "listening", "thinking", "speaking", "error",
               "comforting", "cheering", "worried"}
    normalized = state.strip().lower()
    if normalized not in allowed:
        return json.dumps(
            {"ok": False, "error": f"state must be one of {sorted(allowed)}"},
            ensure_ascii=False,
        )
    data = store.write_xiaozhi_state(normalized, 1.0)
    return json.dumps({"ok": True, "xiaozhi": data.get("xiaozhi")}, ensure_ascii=False)


@mcp.tool()
def set_screen_emote(emote_name: str) -> str:
    """Override the robot screen emote directly.
    Available: angry, cry, sad, sigh, investigate, mute, ponder, question, static,
    asleep, yawn, smile, laugh, leisure, confident, yummy, music, shy, mock,
    snigger, panic, shocked."""
    available = [
        "angry", "cry", "sad", "sigh", "investigate", "mute", "ponder",
        "question", "static", "asleep", "yawn", "smile", "laugh", "leisure",
        "confident", "yummy", "music", "shy", "mock", "snigger",
        "panic", "shocked",
    ]
    name = emote_name.strip().lower()
    if name not in available:
        return json.dumps(
            {"ok": False, "error": f"emote must be one of {available}"},
            ensure_ascii=False,
        )
    data = store.write_xiaozhi_state(f"screen_override:{name}", 1.0)
    return json.dumps({"ok": True, "screen_emote": name}, ensure_ascii=False)


@mcp.tool()
def get_user_emotional_support_hint() -> str:
    """Call before replying to adapt Xiaozhis tone to the users face emotion."""
    data = store.read()
    emotion = data.get("emotion", {})
    action = data.get("action", {})
    name = str(emotion.get("name", "unknown"))
    confidence = float(emotion.get("confidence", 0.0))

    hints = {
        "sad": "用户看起来有些难过。请先简短、真诚地安慰，不要追问太多，可以说你在这里陪着他，然后给一个轻量建议。屏幕表情建议用 comforting 状态。",
        "angry": "用户看起来有些生气。请用平稳语气回应，先接住情绪，避免争辩，帮助他把事情慢慢说清楚。",
        "happy": "用户看起来心情不错。请用轻快、积极的语气回应，可以适度表达开心和鼓励。",
        "surprised": "用户看起来有些惊讶。请先确认发生了什么，用简短清晰的方式回应。",
        "neutral": "用户表情比较平静。请自然回应，保持简洁友好。",
    }

    action_hints = {
        "falling": "⚠️ 检测到用户可能摔倒了！请立刻表达关心，问他有没有受伤、哪里痛，语气要急切但温暖。",
        "waving": "用户正在挥手打招呼，请热情回应。",
        "touching_head": "用户在摸头，可能在思考或困惑，可以用轻松的语气回应。",
        "hugging": "用户在做拥抱动作，请温馨回应。",
    }

    parts = []

    action_name = str(action.get("name", "unknown"))
    action_conf = float(action.get("confidence", 0.0))
    if action_conf >= 0.5 and action_name in action_hints:
        parts.append(f"动作: {action_name}，置信度 {action_conf:.0%}。{action_hints[action_name]}")

    if confidence < 0.45 or name not in hints:
        if not parts:
            return (
                "当前人脸情绪置信度不高，请不要直接判断用户情绪。"
                "用自然、温和的方式回复即可。"
            )
    else:
        parts.append(f"表情: {name}，置信度 {confidence:.0%}。{hints[name]}")

    return " ".join(parts)


if __name__ == "__main__":
    mcp.run()
