"""
Emotion Recognition RDK X3 / RDK 系列兼容 — 配置文件
"""
import os
from pathlib import Path

# ---------- 路径配置 ----------
PROJECT_ROOT = Path(__file__).parent
DATASET_DIR = PROJECT_ROOT / "datasets"
MODELS_DIR = PROJECT_ROOT / "models_trained"
CASCADE_PATH = PROJECT_ROOT / "cascades" / "haarcascade_frontalface_default.xml"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

for d in [DATASET_DIR, MODELS_DIR, OUTPUTS_DIR, PROJECT_ROOT / "cascades"]:
    d.mkdir(parents=True, exist_ok=True)

# ---------- 情感类别 ----------

EMOTIONS_EN = ["angry", "happy", "sad", "surprised", "neutral"]
EMOTIONS_CN = ["愤怒", "高兴", "悲伤", "惊讶", "平静"]
NUM_CLASSES = len(EMOTIONS_EN)

# ---------- 模型参数 ----------
INPUT_SHAPE = (64, 64, 1)
MODEL_INPUT_SIZE = 64

# ---------- 训练参数 ----------
TRAIN_BATCH_SIZE = 32
TRAIN_EPOCHS = 500
TRAIN_VAL_SPLIT = 0.2
TRAIN_PATIENCE = 50

# ---------- 推理参数 ----------
INFERENCE_FRAME_SKIP = 2
INFERENCE_CONFIDENCE = 0.4
DISPLAY_WIDTH = 640
DISPLAY_HEIGHT = 480
CAMERA_ID = 0
USE_MIPI_CAM = False

# ---------- ONNX / TFLite ----------
ONNX_MODEL_PATH = MODELS_DIR / "emotion_model.onnx"
TFLITE_MODEL_PATH = MODELS_DIR / "emotion_model.tflite"
KERAS_MODEL_PATH = MODELS_DIR / "emotion_model.h5"

# ---------- 性能 ----------
NUM_INFERENCE_THREADS = 2
PREDICTION_SMOOTHING = 0.6
