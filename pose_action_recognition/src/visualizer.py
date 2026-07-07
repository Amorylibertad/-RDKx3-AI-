"""
可视化模块 - 绘制骨架、关键点和动作标签
"""
import cv2
import numpy as np
from src.constants import (
    SKELETON_CONNECTIONS, ACTION_COLORS, ACTION_LABELS,
    Action, PoseResult, ActionResult,
)

ENGLISH_LABELS = {
    Action.STANDING: "Standing",
    Action.SITTING: "Sitting",
    Action.FALLING: "Falling",
    Action.TOUCHING_HEAD: "HeadTouch",
    Action.HUGGING: "Hugging",
    Action.WAVING: "Waving",
    Action.UNKNOWN: "Unknown",
}


FONT = cv2.FONT_HERSHEY_SIMPLEX
def _action_to_str(action):
    """Convert action (int or str) to string label"""
    if isinstance(action, str):
        return action
    try:
        return ["standing","sitting","falling","touching_head","hugging","waving"][int(action)]
    except:
        return "unknown"


def draw_skeleton(frame: np.ndarray, pose: PoseResult, color=(0, 255, 0)):
    for idx, kp in enumerate(pose.keypoints):
        if kp.is_valid:
            cv2.circle(frame, (int(kp.x), int(kp.y)), 4, color, -1)
    for (i, j) in SKELETON_CONNECTIONS:
        kp_i, kp_j = pose.keypoints[i], pose.keypoints[j]
        if kp_i.is_valid and kp_j.is_valid:
            pt1 = (int(kp_i.x), int(kp_i.y))
            pt2 = (int(kp_j.x), int(kp_j.y))
            cv2.line(frame, pt1, pt2, color, 2)

def draw_action_label(frame: np.ndarray, result: ActionResult, pose: PoseResult = None):
    if _action_to_str(result.action) == Action.UNKNOWN:
        return
    color = ACTION_COLORS.get(_action_to_str(result.action), (128, 128, 128))
    label = f"{ENGLISH_LABELS.get(_action_to_str(result.action), result.action)} ({result.confidence:.0%})"

    # 在画面顶部居中显示
    h, w = frame.shape[:2]
    text_size = cv2.getTextSize(label, FONT, 1.2, 3)[0]
    x = (w - text_size[0]) // 2
    y = 60

    # 背景
    cv2.rectangle(frame, (x - 10, y - text_size[1] - 10),
                  (x + text_size[0] + 10, y + 10), (0, 0, 0), -1)
    cv2.putText(frame, label, (x, y), FONT, 1.2, color, 3)

def draw_status_panel(frame: np.ndarray, fps: float = 0.0, backend: str = ""):
    h, w = frame.shape[:2]
    lines = []
    if fps > 0:
        lines.append(f"FPS: {fps:.1f}")
    if backend:
        lines.append(f"Backend: {backend}")

    for i, line in enumerate(lines):
        y = h - 20 - i * 25
        cv2.putText(frame, line, (10, y), FONT, 0.6, (200, 200, 200), 1)
