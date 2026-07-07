"""
RDK X3 / RDK 系列兼容 实时表情识别 — 主推理引擎 (BPU 加速版)

架构：
  Camera -> Face Detect -> Emotion Classifier -> Smoothing -> Display

特性：
  - 多线程流水线
  - 帧跳过
  - EMA 预测平滑
  - 自动适配 7 类预训练模型 → 5 类映射
  - 支持 USB / MIPI CSI 摄像头
  - BPU 加速后端 (RDK X3 / RDK 系列兼容)
"""

import cv2
import numpy as np
import time
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, Tuple
import argparse

sys.path.insert(0, str(Path(__file__).parent))

from config import (
    EMOTIONS_EN, EMOTIONS_CN, NUM_CLASSES, MODELS_DIR, INPUT_SHAPE,
    ONNX_MODEL_PATH, TFLITE_MODEL_PATH, KERAS_MODEL_PATH,
    INFERENCE_FRAME_SKIP, INFERENCE_CONFIDENCE,
    DISPLAY_WIDTH, DISPLAY_HEIGHT, CAMERA_ID, USE_MIPI_CAM,
    NUM_INFERENCE_THREADS, PREDICTION_SMOOTHING
)
from utils.face_detector import FaceDetector
from utils.smoother import PredictionSmoother

# 预训练模型（7 类）到我们 5 类的标签映射
# 原: angry(0), disgust(1), scared(2), happy(3), sad(4), surprised(5), neutral(6)
# 目标没有 disgust/fear 两类；将其合并到面部特征最接近的 angry/surprised，
# 避免直接丢弃概率后压低愤怒和惊讶的稳定性。
PRETRAINED_TO_OURS = [0, 3, 4, 5, 6]


def map_pretrained_probs(probs: np.ndarray) -> np.ndarray:
    probs = np.asarray(probs, dtype=np.float32).reshape(-1)
    if len(probs) == NUM_CLASSES:
        return probs
    if len(probs) >= 7:
        mapped = np.array([
            probs[0] + probs[1],  # angry + disgust
            probs[3],             # happy
            probs[4],             # sad
            probs[5] + probs[2],  # surprised + fear
            probs[6],             # neutral
        ], dtype=np.float32)
    elif len(probs) > NUM_CLASSES:
        mapped = probs[PRETRAINED_TO_OURS]
    else:
        return probs
    total = float(mapped.sum())
    return mapped / total if total > 1e-8 else mapped


# ========== 推理后端 ==========

class BPUBackend:
    """RDK X3 / RDK 系列兼容 BPU 加速后端"""
    def __init__(self, model_path: str):
        from hobot_dnn import pyeasy_dnn
        print(f"[BPU] 加载模型: {model_path}")
        self.models = pyeasy_dnn.load(model_path)
        self.model = self.models[0]
        inp_shape = self.model.inputs[0].properties.shape
        out_shape = self.model.outputs[0].properties.shape
        print(f"[BPU] 模型加载成功 输入={inp_shape} 输出={out_shape}")
        # 预热
        dummy = np.zeros(inp_shape, dtype=np.int8)
        self.model.forward([dummy])
        print("[BPU] 预热完成")

    def predict(self, input_blob: np.ndarray) -> np.ndarray:
        # float32 [-1, 1] -> int8
        input_int8 = (input_blob * 127.5).clip(-128, 127).astype(np.int8)
        output = self.model.forward([input_int8])
        out_data = np.array(output[0].buffer).flatten().astype(np.float32)
        # softmax
        out_max = np.max(out_data)
        exp_data = np.exp(out_data - out_max)
        probs = exp_data / np.sum(exp_data)
        # 7类→5类映射
        if len(probs) > NUM_CLASSES:
            probs = map_pretrained_probs(probs)
        return probs


class ONNXBackend:
    def __init__(self, model_path: str, num_threads: int = 2):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = num_threads
        opts.inter_op_num_threads = num_threads
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if "arm" in str(Path(model_path)):
            providers = ["CPUExecutionProvider"]
        else:
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        self.session = ort.InferenceSession(model_path, opts, providers=providers)
        self.input_name = self.session.get_inputs()[0].name

    def predict(self, input_blob: np.ndarray) -> np.ndarray:
        out = self.session.run(None, {self.input_name: input_blob})[0]
        return out[0]


class TFLiteBackend:
    def __init__(self, model_path: str, num_threads: int = 2):
        import tensorflow.lite as tflite
        self.interpreter = tflite.Interpreter(
            model_path=str(model_path),
            num_threads=num_threads,
        )
        self.interpreter.allocate_tensors()
        self.input_details = self.interpreter.get_input_details()
        self.output_details = self.interpreter.get_output_details()

    def predict(self, input_blob: np.ndarray) -> np.ndarray:
        dtype = self.input_details[0]["dtype"]
        if dtype == np.uint8:
            input_quant = ((input_blob + 1.0) * 127.5).clip(0, 255).astype(np.uint8)
            self.interpreter.set_tensor(self.input_details[0]["index"], input_quant)
        else:
            self.interpreter.set_tensor(self.input_details[0]["index"],
                                        input_blob.astype(np.float32))
        self.interpreter.invoke()
        out = self.interpreter.get_tensor(self.output_details[0]["index"])
        return out[0]


class KerasBackend:
    def __init__(self, model_path: str):
        from tensorflow.keras.models import load_model
        self.model = load_model(str(model_path), compile=False)

    def predict(self, input_blob: np.ndarray) -> np.ndarray:
        out = self.model.predict(input_blob, verbose=0)
        return out[0]


# ========== 核心数据类型 ==========

@dataclass
class InferenceResult:
    probs: np.ndarray
    label_idx: int
    confidence: float
    timestamp: float = 0.0


# ========== 核心推理引擎 ==========

class EmotionInferenceEngine:
    def __init__(self, backend: str = "onnx", model_path: Optional[str] = None,
                 num_threads: int = NUM_INFERENCE_THREADS,
                 frame_skip: int = INFERENCE_FRAME_SKIP,
                 smoothing: float = PREDICTION_SMOOTHING):
        self.frame_skip = frame_skip
        self.frame_count = 0
        self.last_result: Optional[InferenceResult] = None
        self.smoother = PredictionSmoother(NUM_CLASSES, alpha=smoothing)
        self.running = True

        if model_path is None:
            if backend == "bpu":
                bpu_path = MODELS_DIR / "emotion_model_bpu.bin"
                if bpu_path.exists():
                    model_path = str(bpu_path)
                else:
                    raise FileNotFoundError(f"BPU 模型不存在: {bpu_path}")
            elif backend == "onnx" and ONNX_MODEL_PATH.exists():
                model_path = str(ONNX_MODEL_PATH)
            elif backend == "tflite" and TFLITE_MODEL_PATH.exists():
                model_path = str(TFLITE_MODEL_PATH)
            elif KERAS_MODEL_PATH.exists():
                model_path = str(KERAS_MODEL_PATH)
                backend = "keras"
            else:
                raise FileNotFoundError(
                    f"未找到模型。先运行:\n  python train.py\n  python export_model.py"
                    f"\n或: python download_pretrained.py"
                )

        print(f"[引擎] 加载模型: {model_path}  (后端: {backend})")
        if backend == "bpu":
            self.backend = BPUBackend(model_path)
        elif backend == "onnx":
            self.backend = ONNXBackend(model_path, num_threads)
        elif backend == "tflite":
            self.backend = TFLiteBackend(model_path, num_threads)
        elif backend == "keras":
            self.backend = KerasBackend(model_path)
        else:
            raise ValueError(f"不支持的后端: {backend}")

        self.preprocess_time = 0.0
        self.inference_time = 0.0

    def predict(self, face_roi: np.ndarray) -> InferenceResult:
        t0 = time.perf_counter()
        face_resized = cv2.resize(face_roi, (INPUT_SHAPE[0], INPUT_SHAPE[1]))
        face_norm = face_resized.astype(np.float32) / 127.5 - 1.0
        input_blob = np.expand_dims(face_norm, axis=(0, -1))

        t1 = time.perf_counter()
        self.preprocess_time = t1 - t0

        probs = self.backend.predict(input_blob)

        # 7 类预训练模型 → 5 类映射 (BPU后端内部已处理)
        if len(probs) > NUM_CLASSES and not isinstance(self.backend, BPUBackend):
            probs = map_pretrained_probs(probs)

        t2 = time.perf_counter()
        self.inference_time = t2 - t1

        label_idx = int(np.argmax(probs))
        confidence = float(probs[label_idx]) if label_idx < len(probs) else 0.0
        return InferenceResult(probs, label_idx, confidence, timestamp=t2)

    def process_frame(self, gray: np.ndarray, face_box: Tuple[int, int, int, int]):
        self.frame_count += 1
        if self.frame_count % (self.frame_skip + 1) != 0 and self.last_result is not None:
            return self.last_result

        fx, fy, fw, fh = face_box
        face_roi = gray[fy:fy + fh, fx:fx + fw]
        if face_roi.size == 0:
            return self.last_result

        result = self.predict(face_roi)
        smoothed_probs = self.smoother.update(result.probs)
        smooth_label = int(np.argmax(smoothed_probs))
        smooth_conf = float(smoothed_probs[smooth_label])
        result = InferenceResult(smoothed_probs, smooth_label, smooth_conf, result.timestamp)
        self.last_result = result
        return result

    def get_fps(self):
        total = self.preprocess_time + self.inference_time
        return 1.0 / total if total > 0 else 0


# ========== 可视化 ==========

def draw_emotion_bars(canvas, probs, label_idx, emotions, emotions_cn):
    h, w = canvas.shape[:2]
    bar_height = h // len(emotions)
    for i, (emo_en, emo_cn) in enumerate(zip(emotions, emotions_cn)):
        prob = float(probs[i])
        y0 = i * bar_height
        y1 = (i + 1) * bar_height - 2
        color = (0, 255, 0) if i == label_idx else (100, 100, 100)
        cv2.rectangle(canvas, (10, y0 + 2), (10 + int(prob * (w - 40)), y1), color, -1)
        text = f"{emo_cn}({emo_en}): {prob * 100:.1f}%"
        cv2.putText(canvas, text, (15, y0 + bar_height // 2 + 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)


# ========== 主函数 ==========

def main():
    parser = argparse.ArgumentParser(description="RDK X3 / RDK 系列兼容 实时表情识别")
    parser.add_argument("--backend", type=str, default="onnx",
                        choices=["onnx", "tflite", "keras", "bpu"])
    parser.add_argument("--model-path", type=str, default=None)
    parser.add_argument("--camera", type=int, default=CAMERA_ID)
    parser.add_argument("--mipi", action="store_true", default=USE_MIPI_CAM,
                        help="使用 RDK X3 / RDK 系列兼容 MIPI CSI 摄像头")
    parser.add_argument("--frame-skip", type=int, default=INFERENCE_FRAME_SKIP)
    parser.add_argument("--smoothing", type=float, default=PREDICTION_SMOOTHING)
    parser.add_argument("--no-display", action="store_true",
                        help="无显示模式（仅日志输出）")
    args = parser.parse_args()

    print("=== RDK X3 / RDK 系列兼容 实时表情识别 ===")

    detector = FaceDetector()
    engine = EmotionInferenceEngine(
        backend=args.backend,
        model_path=args.model_path,
        frame_skip=args.frame_skip,
        smoothing=args.smoothing,
    )

    if args.mipi:
        cap = cv2.VideoCapture("v4l2src device=/dev/video0 ! video/x-raw,width=640,height=480 ! videoconvert ! appsink", cv2.CAP_GSTREAMER)
    else:
        cap = cv2.VideoCapture(args.camera)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, DISPLAY_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, DISPLAY_HEIGHT)

    if not cap.isOpened():
        print(f"[错误] 无法打开摄像头 (camera={args.camera}, mipi={args.mipi})")
        sys.exit(1)

    print(f"[摄像头] {'MIPI CSI' if args.mipi else f'USB #{args.camera}'}")
    print(f"[引擎] 后端={args.backend}, frame_skip={args.frame_skip}, smoothing={args.smoothing}")
    print("按 q 退出")

    frame_count = 0
    fps_timer = time.perf_counter()
    fps_display = 0.0
    inference_fps = 0.0

    while True:
        ret, frame = cap.read()
        if not ret:
            time.sleep(0.01)
            continue

        frame_count += 1
        h, w = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        face_box = detector.detect(gray)

        result = None
        if face_box is not None:
            result = engine.process_frame(gray, face_box)
        elif engine.last_result is not None:
            result = engine.last_result

        if frame_count % 30 == 0:
            now = time.perf_counter()
            elapsed = now - fps_timer
            fps_display = 30.0 / elapsed if elapsed > 0 else 0
            inference_fps = engine.get_fps()
            fps_timer = now

        if not args.no_display:
            display = frame.copy()
            canvas_h = 250
            canvas = np.zeros((canvas_h, 300, 3), dtype=np.uint8)

            if face_box is not None:
                fx, fy, fw, fh = face_box
                label_color = (0, 255, 0) if result and result.confidence > 0.5 else (0, 255, 255)
                cv2.rectangle(display, (fx, fy), (fx + fw, fy + fh), label_color, 2)

                if result:
                    safe_idx = min(result.label_idx, len(EMOTIONS_CN) - 1)
                    label_text = f"{EMOTIONS_CN[safe_idx]} ({result.confidence:.0%})"
                    cv2.putText(display, label_text, (fx, fy - 10),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, label_color, 2)

            if result:
                draw_emotion_bars(canvas, result.probs, result.label_idx,
                                  EMOTIONS_EN, EMOTIONS_CN)

            backend_tag = " [BPU]" if args.backend == "bpu" else ""
            cv2.putText(display, f"FPS: {fps_display:.1f}  Infer: {inference_fps:.1f} Hz{backend_tag}",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)

            cv2.imshow("RDK X3 / RDK 系列兼容 Emotion Recognition", display)
            cv2.imshow("Emotion Probabilities", canvas)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break

    cap.release()
    cv2.destroyAllWindows()

    print("\n=== 运行统计 ===")
    if engine.last_result:
        safe_idx = min(engine.last_result.label_idx, len(EMOTIONS_CN) - 1)
        print(f"最终预测: {EMOTIONS_CN[safe_idx]} "
              f"({engine.last_result.confidence:.1%})")
    print("程序已退出。")


if __name__ == "__main__":
    main()
