"""
动作识别主流程

连接姿态估计 -> 特征提取 -> 几何分类 -> 时序平滑 的完整 pipeline。
"""
from collections import deque
from typing import List
import numpy as np

from src.constants import (
    Action, ActionResult, ACTION_LABELS, PoseResult,
)
from src.features import FeatureVector, extract as extract_features
from src.geometric_classifier import classify as geometric_classify


class ActionRecognizer:
    """实时动作识别器，包含时序平滑。"""

    def __init__(self, window_size: int = 10, min_consistency: int = 5,
                 min_confidence: float = 0.35, cooldown_frames: int = 15):
        self.window_size = window_size
        self.min_consistency = min_consistency
        self.min_confidence = min_confidence
        self.cooldown_frames = cooldown_frames

        # 时序缓冲区
        self._frame_buffer: deque = deque(maxlen=window_size)
        self._action_history: deque = deque(maxlen=window_size)
        self._confidence_history: deque = deque(maxlen=window_size)
        self._prev_fv: FeatureVector = None
        self._last_action = Action.UNKNOWN
        self._last_confidence = 0.0
        self._candidate_action = Action.UNKNOWN
        self._candidate_count = 0
        self._cooldown_counter = 0
        self._standing_counter = 0
        self._invalid_falling_hold = 0
        self._wave_dx_history: deque = deque(maxlen=window_size)
        self._wave_motion_history: deque = deque(maxlen=window_size)

    def reset(self):
        self._frame_buffer.clear()
        self._action_history.clear()
        self._confidence_history.clear()
        self._prev_fv = None
        self._last_action = Action.UNKNOWN
        self._last_confidence = 0.0
        self._candidate_action = Action.UNKNOWN
        self._candidate_count = 0
        self._invalid_falling_hold = 0
        self._wave_dx_history.clear()
        self._wave_motion_history.clear()

    def predict(self, pose: PoseResult) -> ActionResult:
        if not pose.is_valid:
            if self._last_action == Action.FALLING and self._invalid_falling_hold < 5:
                # 摔倒后可能检测不到关键点（遮挡），维持摔倒状态
                self._invalid_falling_hold += 1
                return ActionResult(Action.FALLING, 0.6)
            self._last_action = Action.UNKNOWN
            return ActionResult(Action.UNKNOWN, 0.0)
        self._invalid_falling_hold = 0

        # 1. 提取特征
        fv = extract_features(pose, self._prev_fv)
        self._prev_fv = fv

        # 2. 几何规则分类
        result = geometric_classify(fv, pose.frame_height, pose.frame_width)
        if result.action == Action.WAVING:
            self._wave_dx_history.append(fv.waving_dx)
            self._wave_motion_history.append(fv.waving_motion)
        else:
            self._wave_dx_history.append(0.0)
            self._wave_motion_history.append(0.0)

        # 3. 时序平滑：要求同一动作连续出现，避免窗口内旧帧带来误切换
        self._action_history.append(result.action)
        self._confidence_history.append(result.confidence)

        if result.action == self._candidate_action:
            self._candidate_count += 1
        else:
            self._candidate_action = result.action
            self._candidate_count = 1

        if (
            self._candidate_count >= self.min_consistency
            and result.confidence >= self.min_confidence
        ):
            smoothed_action = self._candidate_action
            if smoothed_action == Action.FALLING and result.confidence < 0.8:
                smoothed_action = self._last_action
            if smoothed_action != self._last_action:
                if self._cooldown_counter <= 0 or smoothed_action == Action.FALLING:
                    self._last_action = smoothed_action
                    self._last_confidence = result.confidence
                    self._cooldown_counter = self.cooldown_frames
            elif result.action == self._last_action:
                self._last_confidence = result.confidence

        # 冷却计数
        if self._cooldown_counter > 0:
            self._cooldown_counter -= 1

        # 站立动作特殊处理：持续站立时才判定
        if self._last_action == Action.STANDING:
            self._standing_counter += 1
        else:
            self._standing_counter = 0

        # 如果检测到摔倒，立即切换（无冷却）
        if result.action == Action.FALLING and result.confidence >= 0.9:
            self._last_action = Action.FALLING
            self._last_confidence = result.confidence
            self._cooldown_counter = self.cooldown_frames

        final_result = ActionResult(
            action=self._last_action,
            confidence=self._last_confidence,
        )
        return final_result

    def _has_real_wave_motion(self) -> bool:
        motions = [m for m in self._wave_motion_history if m > 0.04]
        dirs = [d for d in self._wave_dx_history if abs(d) > 0.04]
        if len(motions) < max(3, self.min_consistency):
            return False
        has_left = any(d < 0 for d in dirs)
        has_right = any(d > 0 for d in dirs)
        return has_left and has_right


class MultiPersonActionRecognizer:
    """多人动作识别（追踪多个人的动作）"""

    def __init__(self, max_people: int = 3, **kwargs):
        self.max_people = max_people
        self._recognizers = {
            i: ActionRecognizer(**kwargs) for i in range(max_people)
        }

    def predict_all(self, poses: List[PoseResult]) -> List[ActionResult]:
        results = []
        for i, pose in enumerate(poses[:self.max_people]):
            result = self._recognizers[i].predict(pose)
            results.append(result)
        return results
