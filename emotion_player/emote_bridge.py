#!/usr/bin/env python3
"""EmoteBridge - 连接表情识别推理和动画播放的桥梁模块"""
import logging
from typing import Optional
from config import EMOTIONS_EN, INFERENCE_CONFIDENCE

logger = logging.getLogger("emote_bridge")

# 5类基础情绪 -> emote_assets 中的动画名称映射
EMOTE_NAME_MAP = {
    "angry":     "angry",
    "happy":     "smile",
    "sad":       "sad",
    "surprised": "shocked",
    "neutral":   "static",
}

# 置信度 -> 可选的变体动画 (当置信度很高时使用更生动的版本)
EMOTE_HIGH_CONF_MAP = {
    "happy":     "laugh",
    "angry":     "angry",
    "surprised": "panic",
    "sad":       "cry",
}


class EmoteBridge:
    """桥梁: 将推理引擎输出的情绪标签映射到 EmotePlayer 动画.
    设计对应 esp_emote_gen_player 的 touch callback -> anim_switch_worker 模式.
    """
    def __init__(self, player, confidence_threshold=INFERENCE_CONFIDENCE):
        self._player = player
        self._threshold = confidence_threshold
        self._current_emotion: Optional[str] = None
        self._dwell_frames = 0
        self._min_dwell = 5  # 最少停留帧数, 避免频繁切换

    def on_emotion_detected(self, emotion_en: str, confidence: float):
        """推理引擎每帧调用此方法 (对应 test_anim_on_touch_press)."""
        if emotion_en not in EMOTE_NAME_MAP:
            return

        # 置信度太低, 不切换
        if confidence < self._threshold:
            return

        # 和当前相同且驻留不足, 不切换
        if emotion_en == self._current_emotion:
            self._dwell_frames += 1
            return

        # 驻留不足, 不切换 (防抖动)
        if self._current_emotion is not None and self._dwell_frames < self._min_dwell:
            self._dwell_frames += 1
            return

        # 选择动画: 高置信度使用更生动的版本
        if confidence > 0.8 and emotion_en in EMOTE_HIGH_CONF_MAP:
            anim_name = EMOTE_HIGH_CONF_MAP[emotion_en]
        else:
            anim_name = EMOTE_NAME_MAP[emotion_en]

        # 切换动画 (对应 emote_gen_player_anim_fade_name)
        if self._player:
            success = self._player.fade_to_emotion(anim_name, repeat=True)
            if success:
                logger.debug("bridge: %s -> %s (conf=%.2f)", emotion_en, anim_name, confidence)
                self._current_emotion = emotion_en
                self._dwell_frames = 0

    def get_current_emotion(self) -> Optional[str]:
        return self._current_emotion
