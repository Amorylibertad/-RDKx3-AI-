"""
姿态识别关键点常量定义
使用 COCO 17 关键点格式（与 MoveNet、OpenPose 兼容）
"""
from dataclasses import dataclass
from typing import Dict, List, Tuple

# COCO 17 关键点索引
NOSE = 0
LEFT_EYE = 1
RIGHT_EYE = 2
LEFT_EAR = 3
RIGHT_EAR = 4
LEFT_SHOULDER = 5
RIGHT_SHOULDER = 6
LEFT_ELBOW = 7
RIGHT_ELBOW = 8
LEFT_WRIST = 9
RIGHT_WRIST = 10
LEFT_HIP = 11
RIGHT_HIP = 12
LEFT_KNEE = 13
RIGHT_KNEE = 14
LEFT_ANKLE = 15
RIGHT_ANKLE = 16

KEYPOINT_NAMES = {
    0: "nose", 1: "left_eye", 2: "right_eye", 3: "left_ear", 4: "right_ear",
    5: "left_shoulder", 6: "right_shoulder", 7: "left_elbow", 8: "right_elbow",
    9: "left_wrist", 10: "right_wrist", 11: "left_hip", 12: "right_hip",
    13: "left_knee", 14: "right_knee", 15: "left_ankle", 16: "right_ankle",
}

SKELETON_CONNECTIONS = [
    (LEFT_EAR, LEFT_EYE), (RIGHT_EAR, RIGHT_EYE),
    (LEFT_EYE, NOSE), (RIGHT_EYE, NOSE),
    (LEFT_SHOULDER, RIGHT_SHOULDER),
    (LEFT_SHOULDER, LEFT_ELBOW), (LEFT_ELBOW, LEFT_WRIST),
    (RIGHT_SHOULDER, RIGHT_ELBOW), (RIGHT_ELBOW, RIGHT_WRIST),
    (LEFT_SHOULDER, LEFT_HIP), (RIGHT_SHOULDER, RIGHT_HIP),
    (LEFT_HIP, RIGHT_HIP),
    (LEFT_HIP, LEFT_KNEE), (LEFT_KNEE, LEFT_ANKLE),
    (RIGHT_HIP, RIGHT_KNEE), (RIGHT_KNEE, RIGHT_ANKLE),
]

HEAD_KEYPOINTS = {NOSE, LEFT_EYE, RIGHT_EYE, LEFT_EAR, RIGHT_EAR}

class Action:
    STANDING = "standing"
    SITTING = "sitting"
    FALLING = "falling"
    TOUCHING_HEAD = "touching_head"
    HUGGING = "hugging"
    WAVING = "waving"
    UNKNOWN = "unknown"

ACTION_LABELS = {
    Action.STANDING: "站立",
    Action.SITTING: "坐着",
    Action.FALLING: "摔倒",
    Action.TOUCHING_HEAD: "摸头",
    Action.HUGGING: "拥抱",
    Action.WAVING: "打招呼",
    Action.UNKNOWN: "未知",
}

ACTION_COLORS = {
    Action.STANDING: (0, 255, 0),
    Action.SITTING: (0, 200, 255),
    Action.FALLING: (0, 0, 255),
    Action.TOUCHING_HEAD: (255, 165, 0),
    Action.HUGGING: (255, 0, 255),
    Action.WAVING: (255, 255, 0),
    Action.UNKNOWN: (128, 128, 128),
}

ALL_ACTIONS = [Action.STANDING, Action.SITTING, Action.FALLING, Action.TOUCHING_HEAD,
               Action.HUGGING, Action.WAVING]

@dataclass
class Keypoint:
    x: float
    y: float
    score: float = 1.0

    @property
    def is_valid(self) -> bool:
        return self.score > 0.3

@dataclass
class PoseResult:
    keypoints: List[Keypoint]
    frame_width: int
    frame_height: int

    def get(self, idx: int) -> Keypoint:
        return self.keypoints[idx]

    @property
    def is_valid(self) -> bool:
        valid_count = sum(1 for kp in self.keypoints if kp.is_valid)
        return valid_count >= 5

@dataclass
class ActionResult:
    action: str = Action.UNKNOWN
    confidence: float = 0.0
    action_cn: str = ""

    def __post_init__(self):
        self.action_cn = ACTION_LABELS.get(self.action, "未知")
