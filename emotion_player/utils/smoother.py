"""
预测结果平滑器 — 使用指数移动平均（EMA）
有效减少相邻帧之间的预测抖动
"""

import numpy as np


class PredictionSmoother:
    def __init__(self, num_classes: int, alpha: float = 0.6):
        """
        alpha: 平滑系数，0=不平滑（完全依赖新值），1=完全平滑（不变）
        推荐 0.6 ~ 0.8
        """
        self.alpha = alpha
        self.num_classes = num_classes
        self.smoothed = None

    def update(self, raw_probs: np.ndarray) -> np.ndarray:
        if self.smoothed is None:
            self.smoothed = raw_probs.copy()
        else:
            self.smoothed = self.alpha * self.smoothed + (1 - self.alpha) * raw_probs
        return self.smoothed

    def reset(self):
        self.smoothed = None

    @property
    def label(self):
        if self.smoothed is None:
            return None
        return int(np.argmax(self.smoothed))

    @property
    def confidence(self):
        if self.smoothed is None:
            return 0.0
        return float(np.max(self.smoothed))
