"""
人脸检测器封装
- 支持 Haar Cascade（CPU 快速检测）
- 可选 OpenCV DNN（更准但稍慢）
"""

import cv2
import numpy as np
from pathlib import Path


class FaceDetector:
    def __init__(self, cascade_path: str = None):
        if cascade_path is None:
            cascade_path = str(
                Path(__file__).parent.parent / "cascades" / "haarcascade_frontalface_default.xml"
            )
        self.cascade = cv2.CascadeClassifier(cascade_path)
        if self.cascade.empty():
            raise RuntimeError(f"无法加载 Haar cascade: {cascade_path}")

    def detect(self, gray: np.ndarray, min_size=(60, 60)):
        """
        检测最大人脸
        返回 (x, y, w, h) 或 None
        """
        faces = self.cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=min_size,
            flags=cv2.CASCADE_SCALE_IMAGE,
        )
        if len(faces) == 0:
            return None
        # 返回面积最大的
        faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
        return faces[0]
