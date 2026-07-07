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
        cascade_paths = []
        if cascade_path is None:
            local_dir = Path(__file__).parent.parent / "cascades"
            opencv_dir = Path("/usr/share/opencv4/haarcascades")
            cascade_paths = [
                local_dir / "haarcascade_frontalface_default.xml",
                opencv_dir / "haarcascade_frontalface_alt2.xml",
                opencv_dir / "haarcascade_frontalface_alt.xml",
                opencv_dir / "haarcascade_eye_tree_eyeglasses.xml",
            ]
        else:
            cascade_paths = [Path(cascade_path)]

        self.cascades = []
        for path in cascade_paths:
            cascade = cv2.CascadeClassifier(str(path))
            if not cascade.empty():
                self.cascades.append(cascade)
        if not self.cascades:
            raise RuntimeError(f"无法加载 Haar cascade: {cascade_paths}")

    def detect(self, gray: np.ndarray, min_size=(60, 60)):
        """
        检测最大人脸
        返回 (x, y, w, h) 或 None
        """
        equalized = cv2.equalizeHist(gray)
        faces = []
        for cascade in self.cascades:
            detected = cascade.detectMultiScale(
                equalized,
                scaleFactor=1.08,
                minNeighbors=4,
                minSize=min_size,
                flags=cv2.CASCADE_SCALE_IMAGE,
            )
            if len(detected):
                faces.extend(detected)
        if len(faces) == 0:
            return None
        # 返回面积最大的
        faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
        return tuple(int(v) for v in faces[0])
