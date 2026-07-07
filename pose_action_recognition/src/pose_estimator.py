"""
姿态估计器 - 支持 MoveNet (TFLite) 和 hobot_dnn (BPU) 两种后端
"""
import numpy as np
from src.constants import Keypoint, PoseResult, KEYPOINT_NAMES

class BasePoseEstimator:
    def __init__(self):
        self.input_size = (192, 192)

    def estimate(self, frame: np.ndarray) -> PoseResult:
        raise NotImplementedError

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class MoveNetEstimator(BasePoseEstimator):
    """基于 TensorFlow Lite 的 MoveNet 姿态估计器"""

    def __init__(self, model_path: str, num_threads: int = 4):
        super().__init__()
        self.model_path = model_path
        self.num_threads = num_threads
        self._interpreter = None

    def _load(self):
        try:
            import tflite_runtime.interpreter as tflite
        except ImportError:
            import tensorflow.lite.python.interpreter as tflite
        self._interpreter = tflite.Interpreter(
            model_path=self.model_path,
            num_threads=self.num_threads,
        )
        self._interpreter.allocate_tensors()
        self._input_details = self._interpreter.get_input_details()
        self._output_details = self._interpreter.get_output_details()
        _, self.input_h, self.input_w, _ = self._input_details[0]["shape"]

    def estimate(self, frame: np.ndarray) -> PoseResult:
        if self._interpreter is None:
            self._load()

        h, w = frame.shape[:2]
        input_dtype = self._input_details[0]["dtype"]
        as_float = input_dtype == np.float32
        input_img = _preprocess(frame, self.input_w, self.input_h, as_float)
        self._interpreter.set_tensor(self._input_details[0]["index"], input_img)
        self._interpreter.invoke()

        raw = self._interpreter.get_tensor(self._output_details[0]["index"])
        if len(raw.shape) == 4:
            kp_data = raw[0, 0]
        else:
            kp_data = raw[0]

        keypoints = []
        for i in range(17):
            y, x, score = float(kp_data[i][0]), float(kp_data[i][1]), float(kp_data[i][2])
            keypoints.append(Keypoint(x=x * w, y=y * h, score=score))

        return PoseResult(keypoints=keypoints, frame_width=w, frame_height=h)


# ─────────────────────────────────────────────────
#  YOLO-pose BPU 后处理
# ─────────────────────────────────────────────────

def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -20, 20)))

def _softmax(x, axis=-1):
    e = np.exp(x - np.max(x, axis=axis, keepdims=True))
    return e / np.sum(e, axis=axis, keepdims=True)

def _yolo_pose_decode(outputs, input_size=640, conf_thresh=0.25):
    """YOLO-pose 后处理解码
    outputs: 9 个 numpy array (stride8: obj,box,kpt × 3 scales)
    """
    strides = [8, 16, 32]
    all_boxes = []
    all_kpts = []
    all_scores = []

    for i, stride in enumerate(strides):
        obj_raw = outputs[i * 3]
        box_raw = outputs[i * 3 + 1]
        kpt_raw = outputs[i * 3 + 2]

        grid = input_size // stride

        # reshape 确保正确维度
        obj = np.array(obj_raw).reshape(grid, grid)
        box_dfl = np.array(box_raw).reshape(grid, grid, 64)
        kpt_data = np.array(kpt_raw).reshape(grid, grid, 17, 3)

        obj_score = _sigmoid(obj)

        # DFL decode
        dfl = box_dfl.reshape(grid, grid, 4, 16)
        weights = np.arange(16, dtype=np.float32)
        dist = np.sum(_softmax(dfl, axis=-1) * weights, axis=-1)  # (grid, grid, 4)

        cy, cx = np.meshgrid(np.arange(grid, dtype=np.float32),
                             np.arange(grid, dtype=np.float32), indexing='ij')
        anchor_x = (cx + 0.5) * stride  # (grid, grid)
        anchor_y = (cy + 0.5) * stride  # (grid, grid)
        x1 = anchor_x - dist[:, :, 0] * stride
        y1 = anchor_y - dist[:, :, 1] * stride
        x2 = anchor_x + dist[:, :, 2] * stride
        y2 = anchor_y + dist[:, :, 3] * stride

        # KPT decode: kpt_data is (grid, grid, 17, 3) → [dx, dy, v_logit]
        kpt_dx = kpt_data[:, :, :, 0]  # (grid, grid, 17)
        kpt_dy = kpt_data[:, :, :, 1]  # (grid, grid, 17)
        kpt_v  = kpt_data[:, :, :, 2]  # (grid, grid, 17)

        kpt_x = anchor_x[:, :, np.newaxis] + kpt_dx * 2.0 * stride  # (grid, grid, 17)
        kpt_y = anchor_y[:, :, np.newaxis] + kpt_dy * 2.0 * stride  # (grid, grid, 17)
        kpt_v_sig = _sigmoid(kpt_v)  # (grid, grid, 17)

        # Filter by confidence
        mask = obj_score > conf_thresh
        ys, xs = np.where(mask)
        for y, x in zip(ys, xs):
            score = float(obj_score[y, x])
            box = np.array([x1[y, x], y1[y, x], x2[y, x], y2[y, x]])
            kpt_xyv = np.stack([kpt_x[y, x], kpt_y[y, x], kpt_v_sig[y, x]], axis=-1)  # (17, 3)
            all_boxes.append(box)
            all_kpts.append(kpt_xyv)
            all_scores.append(score)

    if not all_scores:
        return None

    all_boxes = np.array(all_boxes)
    all_kpts = np.array(all_kpts)
    all_scores = np.array(all_scores)

    # NMS
    keep = _nms(all_boxes, all_scores, 0.5)
    if not keep:
        return None

    # 取面积最大的检测
    areas = (all_boxes[keep, 2] - all_boxes[keep, 0]) * (all_boxes[keep, 3] - all_boxes[keep, 1])
    best = np.argmax(areas)
    idx = keep[best]
    return all_boxes[idx], all_kpts[idx], all_scores[idx]


def _nms(boxes, scores, iou_thresh=0.5):
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        order = order[np.where(iou <= iou_thresh)[0] + 1]
    return keep


class HbbotDnnEstimator(BasePoseEstimator):
    """基于 hobot_dnn 的 BPU 加速姿态估计器（RDK 推荐）"""

    def __init__(self, model_path: str):
        super().__init__()
        self.model_path = model_path
        self._model = None

    def _load(self):
        try:
            from hobot_dnn import pyeasy_dnn as dnn
        except ImportError:
            raise ImportError(
                "hobot_dnn 未安装。请在 RDK 上执行：\n"
                "  pip install hobot-dnn\n"
                "或使用 CPU 模式运行（设置 --backend tflite）"
            )
        models = dnn.load(self.model_path)
        self._model = models[0] if isinstance(models, list) else models
        inputs = self._model.inputs
        if inputs:
            self.input_h = inputs[0].properties.shape[2]
            self.input_w = inputs[0].properties.shape[3]
        print(f"✅ BPU 模型加载成功: {self.model_path}, input={self.input_w}x{self.input_h}")

    def _letterbox(self, frame: np.ndarray):
        import cv2
        h, w = frame.shape[:2]
        scale = min(self.input_w / float(w), self.input_h / float(h))
        new_w = int(round(w * scale))
        new_h = int(round(h * scale))
        resized = cv2.resize(frame, (new_w, new_h))
        canvas = np.zeros((self.input_h, self.input_w, 3), dtype=frame.dtype)
        pad_x = (self.input_w - new_w) // 2
        pad_y = (self.input_h - new_h) // 2
        canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
        return canvas, scale, pad_x, pad_y

    def _bgr_to_nv12(self, frame: np.ndarray) -> np.ndarray:
        import cv2
        yuv = cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_I420)
        h, w = self.input_h, self.input_w
        y = yuv[:h, :]
        u = yuv[h:h + h // 4, :].reshape(h // 2, w // 2)
        v = yuv[h + h // 4:, :].reshape(h // 2, w // 2)
        uv = np.zeros((h // 2, w), dtype=np.uint8)
        uv[:, 0::2] = u
        uv[:, 1::2] = v
        return np.concatenate([y, uv], axis=0)

    def estimate(self, frame: np.ndarray) -> PoseResult:
        if self._model is None:
            self._load()

        h, w = frame.shape[:2]
        letterboxed, scale, pad_x, pad_y = self._letterbox(frame)
        nv12 = self._bgr_to_nv12(letterboxed)

        outputs = self._model.forward(nv12)
        out_bufs = [np.array(out.buffer, dtype=np.float32) for out in outputs]

        result = _yolo_pose_decode(out_bufs, input_size=self.input_w, conf_thresh=0.25)

        if result is None:
            keypoints = [Keypoint(0, 0, 0) for _ in range(17)]
            return PoseResult(keypoints=keypoints, frame_width=w, frame_height=h)

        _, kpt_17x3, _ = result
        keypoints = []
        for i in range(17):
            kx = (float(kpt_17x3[i][0]) - pad_x) / scale
            ky = (float(kpt_17x3[i][1]) - pad_y) / scale
            kx = max(0.0, min(float(w - 1), kx))
            ky = max(0.0, min(float(h - 1), ky))
            kv = float(kpt_17x3[i][2])
            keypoints.append(Keypoint(x=kx, y=ky, score=kv))

        return PoseResult(keypoints=keypoints, frame_width=w, frame_height=h)


def _preprocess(frame: np.ndarray, target_w: int, target_h: int, as_float: bool = False) -> np.ndarray:
    import cv2
    img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    img = cv2.resize(img, (target_w, target_h))
    if as_float:
        img = img.astype(np.float32) / 255.0
        return np.expand_dims(img, axis=0).transpose(0, 3, 1, 2)
    return np.expand_dims(img, axis=0).astype(np.uint8)


def create_estimator(backend: str, model_path: str, **kwargs):
    if backend == "bpu":
        return HbbotDnnEstimator(model_path)
    elif backend == "tflite":
        num_threads = kwargs.get("num_threads", 4)
        return MoveNetEstimator(model_path, num_threads=num_threads)
    else:
        raise ValueError(f"不支持的后端: {backend}。可选: 'tflite', 'bpu'")
