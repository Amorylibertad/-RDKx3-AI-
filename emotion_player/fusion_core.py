#!/usr/bin/env python3
"""Shared fusion policy for RDK X3 / RDK 系列兼容 robot perception and display state.
Enhanced: event detection, proactive care triggers, screen-emote overrides.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


STATE_FILE = Path("/tmp/rdk_robot_state.json")
EVENT_FILE = Path("/tmp/rdk_robot_events.jsonl")
PROACTIVE_FILE = Path("/tmp/rdk_proactive_events.jsonl")


@dataclass
class Signal:
    name: str = "unknown"
    confidence: float = 0.0
    ts: float = 0.0

    @property
    def age(self) -> float:
        return time.time() - self.ts if self.ts else 9999.0

    def is_fresh(self, max_age: float) -> bool:
        return self.ts > 0 and self.age <= max_age


@dataclass
class RobotState:
    emotion: Signal = field(default_factory=Signal)
    action: Signal = field(default_factory=Signal)
    xiaozhi: Signal = field(default_factory=lambda: Signal("idle", 1.0, time.time()))
    screen_override: Signal = field(default_factory=Signal)
    vision: Dict[str, Any] = field(default_factory=dict)
    target_emote: str = "static"
    reason: str = "boot"
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["updated_at_iso"] = time.strftime(
            "%Y-%m-%dT%H:%M:%S%z", time.localtime(self.updated_at)
        )
        return data


class FusionPolicy:
    """Converts perception and assistant states into a screen emote decision."""

    FALLING_MIN_CONFIDENCE = 0.85
    QUIET_ACTIONS = {"standing", "sitting"}
    ACTIVE_XIAOZHI_STATES = {
        "listening",
        "thinking",
        "speaking",
        "wake",
        "error",
        "comforting",
        "cheering",
        "worried",
    }
    URGENT_REASONS = {
        "action:falling",
        "xiaozhi:error",
    }
    EMOTE_HOLD_SECONDS = {
        "panic": 4.0,
        "investigate": 2.6,
        "ponder": 2.6,
        "smile": 2.4,
        "laugh": 3.5,
        "sad": 3.5,
        "angry": 3.5,
        "shocked": 3.0,
        "question": 2.8,
        "shy": 2.8,
        "static": 1.2,
    }

    ACTION_EMOTES = {
        "falling": ("panic", 1.00, "action:falling"),
        "waving": ("smile", 0.76, "action:waving"),
        "hugging": ("shy", 0.72, "action:hugging"),
        "touching_head": ("question", 0.70, "action:touching_head"),
        "standing": ("static", 0.35, "action:standing"),
        "sitting": ("static", 0.35, "action:sitting"),
    }
    EMOTION_EMOTES = {
        "angry": ("angry", 0.55, "emotion:angry"),
        "happy": ("laugh", 0.50, "emotion:happy"),
        "sad": ("sad", 0.50, "emotion:sad"),
        "surprised": ("shocked", 0.52, "emotion:surprised"),
        "neutral": ("static", 0.25, "emotion:neutral"),
    }
    XIAOZHI_EMOTES = {
        "listening": ("investigate", 0.82, "xiaozhi:listening"),
        "thinking": ("ponder", 0.78, "xiaozhi:thinking"),
        "speaking": ("smile", 0.74, "xiaozhi:speaking"),
        "wake": ("shocked", 0.80, "xiaozhi:wake"),
        "error": ("panic", 0.95, "xiaozhi:error"),
        "comforting": ("sad", 0.85, "xiaozhi:comforting"),
        "cheering": ("laugh", 0.85, "xiaozhi:cheering"),
        "worried": ("question", 0.80, "xiaozhi:worried"),
        "idle": ("static", 0.10, "xiaozhi:idle"),
    }

    def __init__(
        self,
        min_switch_interval: float = 0.8,
        emotion_timeout: float = 2.5,
        action_timeout: float = 2.0,
        xiaozhi_timeout: float = 8.0,
        screen_override_timeout: float = 600.0,
    ):
        self.min_switch_interval = min_switch_interval
        self.emotion_timeout = emotion_timeout
        self.action_timeout = action_timeout
        self.xiaozhi_timeout = xiaozhi_timeout
        self.screen_override_timeout = screen_override_timeout
        self._last_emote = "static"
        self._last_reason = "boot"
        self._last_switch = 0.0
        self._hold_until = 0.0

    def _hold_seconds(self, emote: str, reason: str) -> float:
        if reason.startswith("xiaozhi:screen_override"):
            return 1.5
        return self.EMOTE_HOLD_SECONDS.get(emote, 2.0)

    def _can_interrupt_hold(self, reason: str) -> bool:
        return reason in self.URGENT_REASONS or reason.startswith("xiaozhi:screen_override")

    def decide(self, state: RobotState) -> RobotState:
        candidates = [("static", 0.0, "idle")]
        low_light = bool((state.vision or {}).get("low_light", False))

        if state.screen_override.is_fresh(self.screen_override_timeout):
            candidates.append((
                state.screen_override.name,
                100.0 + max(state.screen_override.confidence, 0.8),
                f"xiaozhi:screen_override:{state.screen_override.name}",
            ))
        elif state.screen_override.name != "unknown":
            state.screen_override = Signal()

        if state.action.is_fresh(self.action_timeout):
            action_confidence = state.action.confidence
            if low_light and state.action.name in {
                "falling", "waving", "hugging", "touching_head"
            }:
                action_confidence = 0.0
            if state.action.name == "falling" and action_confidence < self.FALLING_MIN_CONFIDENCE:
                action_confidence = 0.0
            emote, weight, reason = self.ACTION_EMOTES.get(
                state.action.name, ("static", 0.0, "action:unknown")
            )
            if state.action.name == "falling" and action_confidence > 0:
                score = 90.0 + action_confidence
            elif state.action.name in self.QUIET_ACTIONS:
                score = 5.0 + weight * action_confidence
            else:
                score = 55.0 + weight * action_confidence
            candidates.append((emote, score, reason))

        if state.xiaozhi.is_fresh(self.xiaozhi_timeout):
            emote, weight, reason = self.XIAOZHI_EMOTES.get(
                state.xiaozhi.name, ("static", 0.0, "xiaozhi:unknown")
            )
            if state.xiaozhi.name in self.ACTIVE_XIAOZHI_STATES:
                score = 70.0 + weight * max(state.xiaozhi.confidence, 0.8)
            else:
                score = weight * max(state.xiaozhi.confidence, 0.8)
            candidates.append((emote, score, reason))

        if state.emotion.is_fresh(self.emotion_timeout):
            emote, weight, reason = self.EMOTION_EMOTES.get(
                state.emotion.name, ("static", 0.0, "emotion:unknown")
            )
            if state.emotion.name in {"unknown", "neutral"}:
                score = weight * state.emotion.confidence
            else:
                score = 40.0 + weight * state.emotion.confidence
            candidates.append((emote, score, reason))

        emote, _, reason = max(candidates, key=lambda item: item[1])
        now = time.time()
        if (
            emote != self._last_emote
            and now < self._hold_until
            and not self._can_interrupt_hold(reason)
        ):
            emote = self._last_emote
            reason = f"hold:{self._last_reason}"
        elif (
            emote != self._last_emote
            and now - self._last_switch < self.min_switch_interval
            and not self._can_interrupt_hold(reason)
        ):
            emote = self._last_emote
            reason = "hold:min_switch_interval"
        elif emote != self._last_emote:
            self._last_emote = emote
            self._last_reason = reason
            self._last_switch = now
            self._hold_until = now + self._hold_seconds(emote, reason)
        else:
            self._last_reason = reason
            self._hold_until = max(self._hold_until, now + self._hold_seconds(emote, reason) * 0.5)

        state.target_emote = emote
        state.reason = reason
        state.updated_at = now
        return state


class ProactiveEvent:
    """Represents a proactive care event that should trigger Xiaozhi to speak."""

    FALL_DETECTED = "fall_detected"
    SAD_DETECTED = "sad_detected"
    ANGRY_DETECTED = "angry_detected"
    HAPPY_DETECTED = "happy_detected"
    SURPRISED_DETECTED = "surprised_detected"
    WAVING_DETECTED = "waving_detected"
    LONG_SILENCE = "long_silence"

    RESPONSE_TEMPLATES = {
        FALL_DETECTED: {
            "emote": "worried",
            "xiaozhi_state": "worried",
            "messages": [
                "哎呀！你没事吧？摔疼了没有？要不要我帮你看看？",
                "小心小心！摔倒了吗？哪里痛？需要帮忙吗？",
                "天呐！你还好吗？有没有受伤？慢慢起来，别着急。",
            ],
        },
        SAD_DETECTED: {
            "emote": "comforting",
            "xiaozhi_state": "comforting",
            "messages": [
                "看起来你有点不开心呢，我在这里陪着你哦。有什么事可以跟我说说吗？",
                "别难过啦，一切都会好起来的。要不要听个笑话？",
                "我在呢，有什么烦心事想聊聊吗？说出来会好受一些的。",
            ],
        },
        ANGRY_DETECTED: {
            "emote": "question",
            "xiaozhi_state": "comforting",
            "messages": [
                "看起来你有点生气呢，深呼吸一下，慢慢说，我在听。",
                "别着急别着急，有什么事让你不开心吗？跟我说说吧。",
                "先冷静一下下，有什么我可以帮到你的吗？",
            ],
        },
        HAPPY_DETECTED: {
            "emote": "laugh",
            "xiaozhi_state": "cheering",
            "messages": [
                "哇，你今天看起来好开心呀！有什么好事吗？",
                "嘿嘿，看到你好开心，我也很开心呢！",
                "开心就好！笑一笑，十年少～",
            ],
        },
        SURPRISED_DETECTED: {
            "emote": "shocked",
            "xiaozhi_state": "speaking",
            "messages": [
                "哇！你好像很惊讶，发生什么事了？",
                "咦？怎么啦？有什么惊喜吗？",
            ],
        },
        WAVING_DETECTED: {
            "emote": "smile",
            "xiaozhi_state": "speaking",
            "messages": [
                "嗨！你好呀！有什么需要我帮忙的吗？",
                "嘿！看到你了，今天想聊点什么？",
            ],
        },
        LONG_SILENCE: {
            "emote": "static",
            "xiaozhi_state": "idle",
            "messages": [
                "嘿，好久没见你了，最近怎么样？",
                "你在吗？说\"年糕\"就可以叫我哦～",
            ],
        },
    }

    def __init__(self, event_type: str, confidence: float = 1.0):
        self.event_type = event_type
        self.confidence = confidence
        self.ts = time.time()
        import random
        template = self.RESPONSE_TEMPLATES.get(event_type, {})
        msgs = template.get("messages", ["你好！"])
        self.message = random.choice(msgs)
        self.emote = template.get("emote", "static")
        self.xiaozhi_state = template.get("xiaozhi_state", "speaking")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_type": self.event_type,
            "confidence": self.confidence,
            "message": self.message,
            "emote": self.emote,
            "xiaozhi_state": self.xiaozhi_state,
            "ts": self.ts,
        }


class StateStore:
    """Tiny JSON/JSONL bridge for MCP tools and external processes."""

    def __init__(self, state_file: Path = STATE_FILE, event_file: Path = EVENT_FILE):
        self.state_file = state_file
        self.event_file = event_file

    def _write_state(self, data: Dict[str, Any]) -> None:
        tmp = self.state_file.with_name(
            f"{self.state_file.name}.{os.getpid()}.{time.time_ns()}.tmp"
        )
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.state_file)

    def publish(self, state: RobotState) -> None:
        data = state.to_dict()
        self._write_state(data)
        with self.event_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False) + "\n")

    def read(self) -> Dict[str, Any]:
        if not self.state_file.exists():
            return RobotState().to_dict()
        try:
            return json.loads(self.state_file.read_text("utf-8"))
        except Exception:
            return RobotState().to_dict()

    def write_xiaozhi_state(self, name: str, confidence: float = 1.0) -> Dict[str, Any]:
        data = self.read()
        data["xiaozhi"] = {"name": name, "confidence": confidence, "ts": time.time()}
        data["updated_at"] = time.time()
        self._write_state(data)
        return data

    def publish_proactive_event(self, event: ProactiveEvent) -> None:
        """Write a proactive event to the event queue file."""
        with PROACTIVE_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")

    def read_latest_proactive_event(self) -> Optional[Dict[str, Any]]:
        """Read and consume the latest proactive event."""
        if not PROACTIVE_FILE.exists():
            return None
        try:
            lines = PROACTIVE_FILE.read_text("utf-8").strip().split("\n")
            if not lines or not lines[-1]:
                return None
            event = json.loads(lines[-1])
            # Clear the file after reading
            PROACTIVE_FILE.write_text("")
            return event
        except Exception:
            return None


def load_external_xiaozhi_signal(store: StateStore) -> Optional[Signal]:
    try:
        data = store.read()
        xiaozhi = data.get("xiaozhi") or {}
        return Signal(
            str(xiaozhi.get("name", "idle")),
            float(xiaozhi.get("confidence", 1.0)),
            float(xiaozhi.get("ts", 0.0)),
        )
    except Exception:
        return None


def load_external_screen_override_signal(store: StateStore) -> Optional[Signal]:
    try:
        data = store.read()
        override = data.get("screen_override") or {}
        name = str(override.get("name", "unknown"))
        if not name or name == "unknown":
            return Signal()
        return Signal(
            name,
            float(override.get("confidence", 1.0)),
            float(override.get("ts", 0.0)),
        )
    except Exception:
        return None
