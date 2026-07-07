"""
姿态估计器 - 使用 bpu_infer_lib + YOLO11n-pose BPU 模型

相比 hobot_dnn + MoveNet:
- 推理更快 (~11ms vs ~80ms)
- 精度更高 (YOLO11n-pose vs MoveNet Lightning)
- 支持 17 关键点 COCO 格式
"""
import cv2
import numpy as np
from bpu_infer_lib import Infer
from src.constants import Keypoint, PoseResult


class YoloPoseBpuEstimator:
    """基于 bpu_infer_lib 的 YOLO-pose BPU 加速姿态估计器"""

    def __init__(self, model_path: str):
        self.model_path = model_path
        self._infer = None
        self.input_size = (640, 640)

    def _load(self):
        self._infer = Infer(True)
        if not self._infer.load_model(self.model_path):
            raise RuntimeError(f"模型加载失败: {self.model_path}")
        print(f"✅ YOLO-pose BPU 模型加载成功: {self.model_path}")

    def _bgr_to_nv12(self, bgr_img: np.ndarray) -> np.ndarray:
        """BGR 图像转 NV12 格式 (BPU 要求)"""
        resized = cv2.resize(bgr_img, self.input_size)
        yuv_i420 = cv2.cvtColor(resized, cv2.COLOR_BGR2YUV_I420)

        h, w = self.input_size[1], self.input_size[0]
        y = yuv_i420[:h, :]
        u = yuv_i420[h:h + h // 4, :].reshape(h // 2, w // 2)
        v = yuv_i420[h + h // 4:, :].reshape(h // 2, w // 2)

        uv = np.zeros((h // 2, w), dtype=np.uint8)
        uv[:, 0::2] = u
        uv[:, 1::2] = v

        nv12 = np.concatenate([y, uv], axis=0)
        return nv12

    def estimate(self, frame: np.ndarray) -> PoseResult:
        if self._infer is None:
            self._load()

        h, w = frame.shape[:2]

        # 转换为 NV12
        nv12 = self._bgr_to_nv12(frame)

        # 输入数据
        if not self._infer.read_numpy_arr_nv12(nv12, 0):
            raise RuntimeError("输入数据失败")

        # 推理
        self._infer.forward()
        self._infer.get_output()

        # 获取关键点输出 (最后一个输出通常是 keypoints)
        # YOLO-pose 输出格式: [1, 1, 17, 3] 或 [1, 57] (17*3 + 6)
        kp_output = self._infer.get_infer_res_np_float32(-1)

        # 解析关键点
        keypoints = []
        if len(kp_output.shape) >= 3:
            # [1, 17, 3] 或 [1, 1, 17, 3]
            kp_data = kp_output.flatten()
            n_kp = min(len(kp_data) // 3, 17)
            for i in range(n_kp):
                x = float(kp_data[i * 3]) * w
                y = float(kp_data[i * 3 + 1]) * h
                score = float(kp_data[i * 3 + 2])
                keypoints.append(Keypoint(x=x, y=y, score=score))
        else:
            # 扁平输出，尝试解析
            kp_data = kp_output.flatten()
            n_kp = min(len(kp_data) // 3, 17)
            for i in range(n_kp):
                x = float(kp_data[i * 3]) * w
                y = float(kp_data[i * 3 + 1]) * h
                score = float(kp_data[i * 3 + 2])
                keypoints.append(Keypoint(x=x, y=y, score=score))

        # 补齐到 17 个关键点
        while len(keypoints) < 17:
            keypoints.append(Keypoint(0, 0, 0))

        return PoseResult(keypoints=keypoints[:17], frame_width=w, frame_height=h)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def create_estimator(backend: str, model_path: str, **kwargs):
    """工厂函数：创建姿态估计器实例"""
    if backend == "bpu":
        return YoloPoseBpuEstimator(model_path)
    elif backend == "tflite":
        from src.pose_estimator import MoveNetEstimator
        num_threads = kwargs.get("num_threads", 4)
        return MoveNetEstimator(model_path, num_threads=num_threads)
    else:
        raise ValueError(f"不支持的后端: {backend}。可选: 'tflite', 'bpu'")
