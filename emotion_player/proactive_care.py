#!/usr/bin/env python3
"""
proactive_care.py - RDK X3 / RDK 系列兼容 主动关怀引擎

监控融合状态文件，当检测到特定事件（摔倒、伤心等）时，
自动写入主动事件队列，让小智主动说话。

独立线程运行，与 robot_fusion_pipeline.py 并行。
"""
from __future__ import annotations

import json
import logging
import random
import time
import threading
from pathlib import Path
from typing import Optional

from fusion_core import StateStore, ProactiveEvent, RobotState, Signal

logger = logging.getLogger("proactive_care")
FALLING_MIN_CONFIDENCE = 0.85
EMOTION_CARE_MIN_CONFIDENCE = 0.92
EMOTION_CARE_MIN_CONFIDENCE_BY_NAME = {
    "sad": 0.88,
    "angry": 0.88,
    "happy": 0.75,
    "surprised": 0.68,
}
EMOTION_CARE_MIN_MARGIN_BY_NAME = {
    "sad": 0.28,
    "angry": 0.28,
    "happy": 0.34,
    "surprised": 0.22,
}


class ProactiveCareEngine:
    """
    主动关怀引擎：
    - 持续监控 /tmp/rdk_robot_state.json
    - 检测到摔倒 → 立即触发关怀
    - 检测到持续伤心 → 安慰
    - 检测到持续愤怒 → 安抚
    - 检测到挥手 → 打招呼
    - 长时间无互动 → 轻声提醒
    """

    def __init__(self, state_file="/tmp/rdk_robot_state.json",
                 event_file="/tmp/rdk_robot_events.jsonl",
                 check_interval: float = 0.5):
        self.store = StateStore(Path(state_file), Path(event_file))
        self.check_interval = check_interval
        self._running = False
        self._thread: Optional[threading.Thread] = None

        # 防抖：记录上次触发时间，避免重复触发
        self._last_trigger: dict = {}
        # 冷却时间（秒）
        self._cooldowns = {
            ProactiveEvent.FALL_DETECTED: 8.0,        # 摔倒：紧急但避免重复
            ProactiveEvent.SAD_DETECTED: 600.0,      # 伤心：明显持续时才安慰
            ProactiveEvent.ANGRY_DETECTED: 600.0,    # 愤怒：明显持续时才安抚
            ProactiveEvent.HAPPY_DETECTED: 600.0,    # 开心：高置信度持续时才回应
            ProactiveEvent.SURPRISED_DETECTED: 600.0, # 惊讶：高置信度持续时才回应
            ProactiveEvent.WAVING_DETECTED: 30.0,    # 挥手：配合单次举手锁存
            ProactiveEvent.LONG_SILENCE: 300.0,      # 长时间沉默：5分钟冷却
        }
        # 持续检测计数器：情绪需要连续多帧才触发
        self._sustained_counts: dict = {}
        self._sustained_thresholds = {
            ProactiveEvent.SAD_DETECTED: 6,        # 约3秒持续且高置信度才触发
            ProactiveEvent.ANGRY_DETECTED: 6,      # 约3秒持续且高置信度才触发
            ProactiveEvent.HAPPY_DETECTED: 6,      # 约3秒持续且高置信度才触发
            ProactiveEvent.SURPRISED_DETECTED: 6,  # 约3秒持续且高置信度才触发
        }
        # 最后活跃时间（有情绪/动作检测到的时间）
        self._last_activity_time = time.time()
        # 小智是否在对话中（避免打断）
        self._xiaozhi_busy = False
        # 同一次持续挥手只触发一次，手放下后再允许下一次
        self._waving_active = False

    def _can_trigger(self, event_type: str) -> bool:
        """检查是否可以触发（冷却时间内不重复触发）"""
        last = self._last_trigger.get(event_type, 0)
        cooldown = self._cooldowns.get(event_type, 10.0)
        return (time.time() - last) >= cooldown

    def _trigger(self, event_type: str, confidence: float = 1.0):
        """触发主动关怀事件"""
        if not self._can_trigger(event_type):
            return
        event = ProactiveEvent(event_type, confidence)
        self.store.publish_proactive_event(event)
        self._last_trigger[event_type] = time.time()
        logger.info(f"🌟 主动关怀触发: {event_type} -> {event.message[:30]}...")

    def _update_sustained(self, event_type: str, active: bool) -> bool:
        """更新持续计数器，返回是否达到阈值"""
        if active:
            count = self._sustained_counts.get(event_type, 0) + 1
            self._sustained_counts[event_type] = count
            threshold = self._sustained_thresholds.get(event_type, 5)
            return count >= threshold
        else:
            # 衰减
            count = self._sustained_counts.get(event_type, 0)
            self._sustained_counts[event_type] = max(0, count - 2)
            return False

    def _emotion_care_threshold(self, emotion_name: str) -> float:
        return EMOTION_CARE_MIN_CONFIDENCE_BY_NAME.get(
            emotion_name, EMOTION_CARE_MIN_CONFIDENCE
        )

    def _emotion_care_margin_threshold(self, emotion_name: str) -> float:
        return EMOTION_CARE_MIN_MARGIN_BY_NAME.get(emotion_name, 0.18)

    def _emotion_for_care(self, data: dict, now: float) -> tuple[str, float, bool]:
        """Return the best emotion signal for proactive care.

        Published emotion is preferred. If it is absent, use the instantaneous
        raw face emotion from vision, but still let the sustained counter enforce
        the 3-second proactive-care requirement.
        """
        vision = data.get("vision", {})

        vision_ts = float(vision.get("ts", 0.0))
        vision_fresh = (now - vision_ts) < 3.0 if vision_ts else False
        raw_name = str(vision.get("raw_emotion_label", "unknown"))
        raw_conf = float(vision.get("raw_emotion_confidence", 0.0) or 0.0)
        raw_margin = float(vision.get("raw_emotion_margin", 0.0) or 0.0)
        raw_margin_ok = bool(vision.get("raw_emotion_margin_ok", False))
        face_detected = bool(vision.get("face_detected", False))
        face_quality_ok = bool(vision.get("face_quality_ok", False))
        if vision_fresh and raw_name in ("neutral", "static"):
            return "unknown", 0.0, False
        raw_fresh = (
            vision_fresh
            and face_detected
            and face_quality_ok
            and raw_margin_ok
            and raw_name != "unknown"
            and raw_conf >= 0.5
            and raw_margin >= self._emotion_care_margin_threshold(raw_name)
        )
        if raw_fresh:
            return raw_name, raw_conf, True

        emotion = data.get("emotion", {})
        emotion_name = str(emotion.get("name", "unknown"))
        emotion_conf = float(emotion.get("confidence", 0.0))
        emotion_ts = float(emotion.get("ts", 0.0))
        emotion_fresh = (
            emotion_conf >= self._emotion_care_threshold(emotion_name)
            and (now - emotion_ts) < 3.0
            and emotion_name not in ("unknown", "neutral", "static")
        )
        return emotion_name, emotion_conf, emotion_fresh

    def _check_state(self):
        """检查当前状态并决定是否触发事件"""
        data = self.store.read()

        action = data.get("action", {})
        xiaozhi = data.get("xiaozhi", {})
        vision = data.get("vision", {})

        action_name = str(action.get("name", "unknown"))
        action_conf = float(action.get("confidence", 0.0))
        action_ts = float(action.get("ts", 0.0))

        xiaozhi_name = str(xiaozhi.get("name", "idle"))
        xiaozhi_ts = float(xiaozhi.get("ts", 0.0))
        low_light = bool(vision.get("low_light", False))
        vision_ts = float(vision.get("ts", 0.0))
        vision_fresh = (time.time() - vision_ts) < 3.0 if vision_ts else False
        now = time.time()

        # === 1. 摔倒检测（最高优先级，立即触发）===
        if action_name == "falling" and action_conf >= FALLING_MIN_CONFIDENCE and (now - action_ts) < 3.0:
            if vision_fresh and low_light:
                logger.info("暗光环境跳过摔倒主动关怀")
                self._last_activity_time = now
                return
            self._trigger(ProactiveEvent.FALL_DETECTED, action_conf)
            self._last_activity_time = now
            return  # 摔倒优先，不检查其他

        # 判断小智是否在忙（speaking/listening/thinking）
        self._xiaozhi_busy = xiaozhi_name in ("speaking", "listening", "thinking")
        if self._xiaozhi_busy:
            return  # 小智在忙，不打断

        emotion_name, emotion_conf, emotion_fresh = self._emotion_for_care(data, now)

        # === 2. 情绪持续检测 ===
        # 表情关怀：可使用即时表情，但必须持续稳定约 3 秒。
        emotion_event_map = {
            "sad": ProactiveEvent.SAD_DETECTED,
            "angry": ProactiveEvent.ANGRY_DETECTED,
            "happy": ProactiveEvent.HAPPY_DETECTED,
            "surprised": ProactiveEvent.SURPRISED_DETECTED,
        }
        for name, event_type in emotion_event_map.items():
            min_confidence = self._emotion_care_threshold(name)
            active = (
                emotion_fresh
                and emotion_name == name
                and emotion_conf >= min_confidence
            )
            if self._update_sustained(event_type, active):
                self._trigger(event_type, emotion_conf)

        # === 3. 动作检测 ===
        action_fresh = action_conf >= 0.5 and (now - action_ts) < 3.0

        # 挥手打招呼：同一次持续举手只触发一次
        if (not (vision_fresh and low_light)) and action_fresh and action_name == "waving" and action_conf >= 0.55:
            if not self._waving_active:
                self._trigger(ProactiveEvent.WAVING_DETECTED, action_conf)
            self._waving_active = True
        else:
            self._waving_active = False

        # 更新活跃时间
        if emotion_fresh or action_fresh:
            self._last_activity_time = now

        # === 4. 长时间无互动 ===
        silence_duration = now - self._last_activity_time
        if silence_duration > 300.0 and xiaozhi_name == "idle":
            self._trigger(ProactiveEvent.LONG_SILENCE, 1.0)

    def _run_loop(self):
        """主循环"""
        logger.info("🌟 主动关怀引擎启动")
        while self._running:
            try:
                self._check_state()
            except Exception as e:
                logger.warning(f"主动关怀检查错误: {e}")
            time.sleep(self.check_interval)
        logger.info("🌟 主动关怀引擎停止")

    def start(self):
        """启动主动关怀引擎（后台线程）"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="proactive_care")
        self._thread.start()

    def stop(self):
        """停止主动关怀引擎"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
