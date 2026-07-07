#!/usr/bin/env python3
"""RDK X3 / RDK 系列兼容 robot fusion pipeline.

One camera feed drives face emotion, pose action, screen emotes,
a small JSON state bridge that Xiaozhi/MCP can read,
AND a proactive care engine that triggers Xiaozhi to speak.
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

# Import emotion_player's own config FIRST (before adding emotions_rdk to path)
from config import CAMERA_ID, EMOTIONS_EN, INFERENCE_CONFIDENCE
from emote_player import EmotePlayer
from fusion_core import (
    FusionPolicy,
    ProactiveEvent,
    RobotState,
    Signal,
    StateStore,
    load_external_xiaozhi_signal,
    load_external_screen_override_signal,
)
from proactive_care import ProactiveCareEngine

logger = logging.getLogger("robot_fusion")
LOW_LIGHT_MEAN_THRESHOLD = 35.0
LOW_LIGHT_DARK_RATIO_THRESHOLD = 0.72
LOW_LIGHT_LOOP_SLEEP = 0.12
EMOTION_MIN_CONFIDENCE = 0.65
EMOTION_STABLE_FRAMES = 3
EMOTION_STALE_CLEAR_SECONDS = 2.0
EMOTION_FACE_DETECT_MIN_SIZE = (40, 40)
EMOTION_MIN_FACE_RATIO = 0.015
EMOTION_MIN_BLUR_VARIANCE = 25.0
EMOTION_MIN_PROB_MARGIN = 0.18
EMOTION_MIN_PROB_MARGIN_BY_NAME = {
    "angry": 0.24,
    "happy": 0.34,
    "sad": 0.22,
    "surprised": 0.16,
    "neutral": 0.18,
}
EMOTION_POSE_MIN_CONFIDENCE = 0.68
EMOTION_NEGATIVE_LABELS = {"angry", "sad"}
EMOTION_CAREFUL_LABELS = {"angry", "sad", "surprised"}
EMOTION_HAPPY_MIN_MARGIN = 0.34
EMOTION_HAAR_CONFIDENCE = {
    "angry": 0.78,
    "happy": 0.80,
    "sad": 0.74,
    "surprised": 0.68,
    "neutral": 0.66,
}
EMOTION_POSE_CONFIDENCE = {
    "angry": 0.78,
    "happy": 0.78,
    "sad": 0.76,
    "surprised": 0.72,
    "neutral": 0.70,
}
EMOTION_NEUTRAL_FALLBACK_CONFIDENCE = 0.42
CAMERA_RETRY_SECONDS = 10.0
CAMERA_MISSING_LOOP_SLEEP = 0.2
DEMO_EVENT_SCENARIOS = {
    "angry": ("emotion", "angry", 0.96),
    "happy": ("emotion", "happy", 0.96),
    "sad": ("emotion", "sad", 0.96),
    "surprised": ("emotion", "surprised", 0.94),
    "neutral": ("emotion", "neutral", 0.96),
    "standing": ("action", "standing", 0.92),
    "sitting": ("action", "sitting", 0.92),
    "touching_head": ("action", "touching_head", 0.95),
    "waving": ("action", "waving", 0.96),
    "hugging": ("action", "hugging", 0.94),
    "falling": ("action", "falling", 0.98),
}


class MjpegStreamer:
    def __init__(self, host: str = "0.0.0.0", port: int = 8090, fps: float = 8.0):
        self.host = host
        self.port = port
        self.min_interval = 1.0 / max(1.0, fps)
        self._lock = threading.Lock()
        self._jpeg: Optional[bytes] = None
        self._last_encode = 0.0
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def update(self, frame) -> None:
        now = time.time()
        if now - self._last_encode < self.min_interval:
            return
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        if not ok:
            return
        with self._lock:
            self._jpeg = buf.tobytes()
            self._last_encode = now

    def latest(self) -> Optional[bytes]:
        with self._lock:
            return self._jpeg

    def start(self) -> None:
        if self.port <= 0:
            return
        streamer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _format, *args):
                return

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    body = (
                        b"<!doctype html><html><head><meta charset='utf-8'>"
                        b"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                        b"<title>RDK Camera</title>"
                        b"<style>body{margin:0;background:#111;color:#eee;font-family:sans-serif;}"
                        b"main{min-height:100vh;display:grid;place-items:center;}"
                        b"img{max-width:100vw;max-height:100vh;object-fit:contain;}</style>"
                        b"</head><body><main><img src='/stream.mjpg'></main></body></html>"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path != "/stream.mjpg":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.end_headers()
                try:
                    while True:
                        jpeg = streamer.latest()
                        if jpeg is None:
                            time.sleep(0.05)
                            continue
                        self.wfile.write(b"--frame\r\n")
                        self.wfile.write(b"Content-Type: image/jpeg\r\n")
                        self.wfile.write(f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii"))
                        self.wfile.write(jpeg)
                        self.wfile.write(b"\r\n")
                        time.sleep(streamer.min_interval)
                except (BrokenPipeError, ConnectionResetError):
                    return

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
            name="mjpeg_streamer",
        )
        self._thread.start()
        logger.info("camera stream ready: http://%s:%d/", self.host, self.port)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None


class LanScreenController:
    """Read one-way, atomic screen commands without touching shared state."""

    def __init__(self, command_file: Path, available_emotes: set[str]):
        self.command_file = command_file
        self.available_emotes = available_emotes
        self._last_mtime_ns = -1
        self._last_command_id = ""
        self._active_name: Optional[str] = None
        self._active_until = 0.0

    def _load_if_changed(self, now: float) -> None:
        try:
            mtime_ns = self.command_file.stat().st_mtime_ns
        except OSError:
            return
        if mtime_ns == self._last_mtime_ns:
            return
        self._last_mtime_ns = mtime_ns
        try:
            command = json.loads(self.command_file.read_text("utf-8"))
            command_id = str(command.get("command_id", ""))
            if not command_id or command_id == self._last_command_id:
                return
            self._last_command_id = command_id
            if command.get("command_type") != "set_screen_emote":
                logger.warning("ignored unsupported LAN command: %s", command.get("command_type"))
                return
            if float(command.get("expires_at", 0.0)) < now:
                logger.info("ignored expired LAN screen command: %s", command_id)
                return
            name = str(command.get("emote", "")).strip().lower()
            if name == "auto":
                self._active_name = None
                self._active_until = 0.0
                logger.info("LAN screen override cleared: %s", command_id)
                return
            if name not in self.available_emotes:
                logger.warning("ignored unknown LAN emote: %s", name)
                return
            duration = max(1.0, min(float(command.get("duration_seconds", 8.0)), 300.0))
            self._active_name = name
            self._active_until = now + duration
            logger.info(
                "LAN screen override accepted: %s for %.1fs (%s)",
                name,
                duration,
                command_id,
            )
        except Exception as exc:
            logger.warning("invalid LAN screen command: %s", exc)

    def signal(self, now: float) -> Optional[Signal]:
        self._load_if_changed(now)
        if self._active_name and now < self._active_until:
            return Signal(self._active_name, 1.0, now)
        if self._active_name:
            logger.info("LAN screen override expired: %s", self._active_name)
            self._active_name = None
            self._active_until = 0.0
        return None


class DemoEventController:
    """Read first-round demo commands and inject temporary perception signals."""

    def __init__(self, command_file: Path):
        self.command_file = command_file
        self._last_mtime_ns = -1
        self._last_command_id = ""
        self._active_scenario: Optional[str] = None
        self._active_until = 0.0

    def _load_if_changed(self, now: float) -> None:
        try:
            mtime_ns = self.command_file.stat().st_mtime_ns
        except OSError:
            return
        if mtime_ns == self._last_mtime_ns:
            return
        self._last_mtime_ns = mtime_ns
        try:
            command = json.loads(self.command_file.read_text("utf-8"))
            command_id = str(command.get("command_id", ""))
            if not command_id or command_id == self._last_command_id:
                return
            self._last_command_id = command_id
            if command.get("command_type") != "demo_event":
                logger.warning("ignored unsupported demo command: %s", command.get("command_type"))
                return
            if float(command.get("expires_at", 0.0)) < now:
                logger.info("ignored expired demo command: %s", command_id)
                return
            scenario = str(command.get("scenario", "")).strip().lower()
            if scenario == "auto":
                self._active_scenario = None
                self._active_until = 0.0
                logger.info("first-round demo mode cleared: %s", command_id)
                return
            if scenario not in DEMO_EVENT_SCENARIOS:
                logger.warning("ignored unknown demo scenario: %s", scenario)
                return
            duration = max(2.0, min(float(command.get("duration_seconds", 8.0)), 60.0))
            self._active_scenario = scenario
            self._active_until = now + duration
            logger.info("first-round demo mode accepted: %s for %.1fs (%s)", scenario, duration, command_id)
        except Exception as exc:
            logger.warning("invalid demo command: %s", exc)

    def apply(self, state: RobotState, now: float) -> RobotState:
        self._load_if_changed(now)
        if self._active_scenario and now >= self._active_until:
            logger.info("first-round demo mode expired: %s", self._active_scenario)
            self._active_scenario = None
            self._active_until = 0.0
        if not self._active_scenario:
            return state
        signal_type, name, confidence = DEMO_EVENT_SCENARIOS[self._active_scenario]
        if signal_type == "emotion":
            state.emotion = Signal(name, confidence, now)
        elif signal_type == "action":
            state.action = Signal(name, confidence, now)
        state.vision = dict(state.vision or {})
        state.vision.update({
            "demo_mode": True,
            "demo_scenario": self._active_scenario,
            "demo_until": self._active_until,
        })
        return state


def _face_quality_metrics(gray, face_box):
    fx, fy, fw, fh = face_box
    h, w = gray.shape[:2]
    face_ratio = (fw * fh) / float(max(1, w * h))
    roi = gray[fy:fy + fh, fx:fx + fw]
    if roi.size == 0:
        return face_ratio, 0.0
    blur_var = float(cv2.Laplacian(roi, cv2.CV_64F).var())
    return face_ratio, blur_var


def _face_quality_ok(gray, face_box) -> bool:
    face_ratio, blur_var = _face_quality_metrics(gray, face_box)
    if face_ratio < EMOTION_MIN_FACE_RATIO:
        return False
    return blur_var >= EMOTION_MIN_BLUR_VARIANCE


def _emotion_margin_ok(probs) -> bool:
    return _emotion_margin(probs) >= EMOTION_MIN_PROB_MARGIN


def _emotion_margin(probs) -> float:
    if probs is None or len(probs) < 2:
        return 0.0
    top2 = sorted((float(p) for p in probs), reverse=True)[:2]
    return top2[0] - top2[1]


def _emotion_margin_threshold(emotion_name: str) -> float:
    return EMOTION_MIN_PROB_MARGIN_BY_NAME.get(
        emotion_name, EMOTION_MIN_PROB_MARGIN
    )


def _scale_face_box(face_box, frame_shape, scale=1.0, y_shift=0.0):
    x, y, w, h = face_box
    frame_h, frame_w = frame_shape[:2]
    size = max(w, h) * scale
    cx = x + w / 2
    cy = y + h / 2 + h * y_shift
    return _clamp_face_box(cx, cy, size, frame_w, frame_h)


def _face_box_variants(face_box, face_source, frame_shape):
    if face_box is None:
        return []
    if face_source == "haar":
        specs = ((1.00, 0.00), (1.12, 0.04))
    else:
        specs = ((1.00, 0.00), (1.12, 0.06), (0.92, -0.02))
    variants = []
    seen = set()
    for scale, y_shift in specs:
        box = _scale_face_box(face_box, frame_shape, scale=scale, y_shift=y_shift)
        if box not in seen:
            seen.add(box)
            variants.append(box)
    return variants


def _emotion_threshold(face_source: str, emotion_name: str, base_confidence: float) -> float:
    table = EMOTION_POSE_CONFIDENCE if face_source == "pose" else EMOTION_HAAR_CONFIDENCE
    threshold = max(base_confidence, EMOTION_MIN_CONFIDENCE, table.get(emotion_name, EMOTION_MIN_CONFIDENCE))
    if face_source == "pose":
        threshold = max(threshold, EMOTION_POSE_MIN_CONFIDENCE)
    return threshold


def _required_stable_frames(face_source: str, emotion_name: str) -> int:
    if face_source == "pose" and emotion_name in EMOTION_NEGATIVE_LABELS:
        return 6
    if face_source == "pose":
        return 4
    if emotion_name in EMOTION_NEGATIVE_LABELS:
        return 4
    if emotion_name == "surprised":
        return 4
    return EMOTION_STABLE_FRAMES


def _classify_emotion(emotion_engine, gray, face_boxes, face_source):
    results = []
    for box in face_boxes:
        x, y, w, h = box
        roi = gray[y:y + h, x:x + w]
        if roi.size == 0:
            continue
        result = emotion_engine.predict(roi)
        if result is not None and result.probs is not None:
            results.append((result, box))
    if not results:
        return None

    probs = np.mean([r.probs for r, _ in results], axis=0)
    if hasattr(emotion_engine, "smoother"):
        probs = emotion_engine.smoother.update(probs)
    label_idx = int(np.argmax(probs))
    confidence = float(probs[label_idx])
    vote_count = sum(1 for r, _ in results if int(r.label_idx) == label_idx)
    idx = min(label_idx, len(EMOTIONS_EN) - 1)
    emotion_name = EMOTIONS_EN[idx]
    margin = _emotion_margin(probs)

    return {
        "name": emotion_name,
        "label_idx": label_idx,
        "confidence": confidence,
        "probs": probs,
        "margin": margin,
        "vote_count": vote_count,
        "variant_count": len(results),
        "box": results[0][1],
        "source": face_source,
    }


def _emotion_publishable(classification, face_source, base_confidence) -> bool:
    if not classification:
        return False
    name = classification["name"]
    confidence = classification["confidence"]
    margin = classification["margin"]
    threshold = _emotion_threshold(face_source, name, base_confidence)
    margin_threshold = _emotion_margin_threshold(name)
    if confidence < threshold or margin < margin_threshold:
        return False
    if name == "happy" and margin < EMOTION_HAPPY_MIN_MARGIN:
        return False
    if name in EMOTION_CAREFUL_LABELS:
        required_votes = min(2, classification["variant_count"])
        multi_crop_agrees = classification["vote_count"] >= required_votes
        exceptionally_strong = (
            confidence >= max(0.90, threshold + 0.12)
            and margin >= margin_threshold + 0.12
        )
        if not multi_crop_agrees and not exceptionally_strong:
            return False
    if face_source == "pose" and name in EMOTION_NEGATIVE_LABELS:
        return margin >= 0.32 and classification["vote_count"] >= 2
    return True


def _neutral_fallback(classification, face_source) -> bool:
    if not classification:
        return False
    if classification["name"] not in EMOTION_NEGATIVE_LABELS:
        return False
    return classification["confidence"] >= 0.60 and classification["margin"] >= EMOTION_MIN_PROB_MARGIN


def _valid_pose_point(pose, idx: int):
    if pose is None or idx >= len(pose.keypoints):
        return None
    kp = pose.keypoints[idx]
    if not kp.is_valid:
        return None
    return float(kp.x), float(kp.y)


def _clamp_face_box(cx: float, cy: float, size: float, frame_w: int, frame_h: int):
    size = int(max(40, min(size, min(frame_w, frame_h) * 0.30)))
    x = int(round(cx - size / 2))
    y = int(round(cy - size / 2))
    x = max(0, min(x, frame_w - size))
    y = max(0, min(y, frame_h - size))
    return (x, y, size, size)


def _pose_face_box(pose, frame_shape):
    if pose is None or not pose.is_valid:
        return None
    frame_h, frame_w = frame_shape[:2]
    head_points = [p for p in (_valid_pose_point(pose, i) for i in (0, 1, 2, 3, 4)) if p is not None]
    left_shoulder = _valid_pose_point(pose, 5)
    right_shoulder = _valid_pose_point(pose, 6)

    shoulder_width = 0.0
    shoulder_mid = None
    if left_shoulder and right_shoulder:
        shoulder_width = abs(right_shoulder[0] - left_shoulder[0])
        shoulder_mid = (
            (left_shoulder[0] + right_shoulder[0]) / 2,
            (left_shoulder[1] + right_shoulder[1]) / 2,
        )

    if head_points:
        xs = [p[0] for p in head_points]
        ys = [p[1] for p in head_points]
        cx = sum(xs) / len(xs)
        cy = sum(ys) / len(ys)
        span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
        size = max(span * 2.2, shoulder_width * 0.45, frame_w * 0.08)
        if shoulder_mid:
            # Shift slightly down from nose/eye-only detections to include mouth/chin.
            cy = min(cy + size * 0.18, shoulder_mid[1] - size * 0.15)
        return _clamp_face_box(cx, cy, size, frame_w, frame_h)

    return None


def _default_project_path(project_name: str) -> str:
    candidates = [
        PROJECT_ROOT.parent / project_name,
        Path("/home/sunrise") / project_name,
    ]
    parents = list(PROJECT_ROOT.parents)
    if len(parents) > 3:
        candidates.append(parents[3] / project_name / "home" / "sunrise" / project_name)
    for path in candidates:
        if path.exists():
            return str(path)
    return str(candidates[0])


def _add_pose_project(pose_project: str) -> bool:
    pose_root = Path(pose_project).expanduser().resolve()
    if not pose_root.exists():
        logger.warning("pose project not found: %s", pose_root)
        return False
    sys.path.insert(0, str(pose_root))
    return True


def _add_emotion_project(emotion_project: str) -> bool:
    emotion_root = Path(emotion_project).expanduser().resolve()
    if not emotion_root.exists():
        logger.warning("emotion project not found: %s", emotion_root)
        return False
    # Insert at front so emotions_rdk's config.py takes priority
    sys.path.insert(0, str(emotion_root))
    # CRITICAL: remove cached 'config' module so rdk_inference gets
    # emotions_rdk/config.py (not emotion_player/config.py)
    if "config" in sys.modules:
        del sys.modules["config"]
        logger.info("cleared cached config module for emotions_rdk")
    return True


def _create_pose_stack(args):
    if args.no_pose:
        return None, None, None
    if not _add_pose_project(args.pose_project):
        return None, None, None

    from run import resolve_model_path
    from src.action_recognizer import ActionRecognizer
    from src.pose_estimator import create_estimator

    model_path = args.pose_model or resolve_model_path(args.pose_backend)
    if not model_path:
        logger.warning("pose model missing, pose fusion disabled")
        return None, None, None

    estimator = create_estimator(args.pose_backend, model_path)
    recognizer = ActionRecognizer(
        window_size=args.pose_window,
        min_consistency=args.pose_consistency,
        min_confidence=args.pose_confidence,
    )
    logger.info("pose enabled: backend=%s model=%s", args.pose_backend, model_path)
    return estimator, recognizer, None


def _open_camera(camera_id: int):
    cap = cv2.VideoCapture(camera_id)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if cap.isOpened():
        return cap
    cap.release()
    return None


def parse_args():
    parser = argparse.ArgumentParser(description="RDK X3 / RDK 系列兼容 robot multimodal fusion")
    parser.add_argument("--camera", type=int, default=CAMERA_ID)
    parser.add_argument("--width", type=int, default=800)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--emotion-backend", choices=["onnx", "tflite", "keras", "bpu"], default="onnx")
    parser.add_argument("--emotion-frame-skip", type=int, default=2)
    parser.add_argument("--emotion-smoothing", type=float, default=0.6)
    parser.add_argument("--emotion-confidence", type=float, default=INFERENCE_CONFIDENCE)
    parser.add_argument(
        "--emotion-project",
        default=_default_project_path("emotions_rdk"),
        help="path to emotions_rdk project",
    )
    parser.add_argument("--no-emotion", action="store_true")
    parser.add_argument("--no-pose", action="store_true")
    parser.add_argument(
        "--pose-project",
        default=_default_project_path("bpu-pose-action-recognition"),
        help="path to bpu-pose-action-recognition project",
    )
    parser.add_argument("--pose-backend", choices=["tflite", "bpu"], default="tflite")
    parser.add_argument("--pose-model", default="")
    parser.add_argument("--pose-window", type=int, default=10)
    parser.add_argument("--pose-consistency", type=int, default=5)
    parser.add_argument("--pose-confidence", type=float, default=0.35)
    parser.add_argument("--state-file", default="/tmp/rdk_robot_state.json")
    parser.add_argument("--event-file", default="/tmp/rdk_robot_events.jsonl")
    parser.add_argument("--lan-control-file", default="/tmp/rdk_lan_screen_command.json")
    parser.add_argument("--demo-control-file", default="/tmp/rdk_demo_event_command.json")
    parser.add_argument("--no-proactive", action="store_true", help="Disable proactive care engine")
    parser.add_argument("--debug-view", action="store_true")
    parser.add_argument("--stream-host", default="0.0.0.0")
    parser.add_argument("--stream-port", type=int, default=0)
    parser.add_argument("--stream-fps", type=float, default=8.0)
    parser.add_argument("--loop-sleep", type=float, default=0.03, help="main loop sleep seconds")
    return parser.parse_args()


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args()

    player = EmotePlayer(
        asset_dir=PROJECT_ROOT / "emote_assets",
        backend="auto",
        display_size=(args.width, args.height),
    )
    if player.load_manifest() == 0:
        raise RuntimeError("no emote assets loaded")
    player.start(fullscreen=args.fullscreen)
    player.play_emotion("static", repeat=True)

    lan_screen_controller = LanScreenController(
        Path(args.lan_control_file),
        {entry.name for entry in player.manifest},
    )
    demo_event_controller = DemoEventController(Path(args.demo_control_file))
    store = StateStore(Path(args.state_file), Path(args.event_file))
    policy = FusionPolicy()
    robot_state = RobotState()
    streamer = None
    if args.stream_port > 0:
        streamer = MjpegStreamer(args.stream_host, args.stream_port, args.stream_fps)
        streamer.start()

    # === 启动主动关怀引擎 ===
    care_engine = None
    if not args.no_proactive:
        care_engine = ProactiveCareEngine(
            state_file=args.state_file,
            event_file=args.event_file,
            check_interval=0.5,
        )
        care_engine.start()
        logger.info("🌟 proactive care engine started")

    emotion_engine = None
    face_detector = None
    if not args.no_emotion:
        if _add_emotion_project(args.emotion_project):
            from rdk_inference import EmotionInferenceEngine
            from utils.face_detector import FaceDetector

            emotion_engine = EmotionInferenceEngine(
                backend=args.emotion_backend,
                frame_skip=args.emotion_frame_skip,
                smoothing=args.emotion_smoothing,
            )
            face_detector = FaceDetector()
            logger.info("emotion engine loaded: backend=%s", args.emotion_backend)
        else:
            logger.warning("emotion project not found, emotion disabled")

    pose_estimator, action_recognizer, _ = _create_pose_stack(args)

    cap = _open_camera(args.camera)
    next_camera_retry = time.time() + CAMERA_RETRY_SECONDS
    if cap is None:
        logger.warning(
            "camera unavailable: %s; starting screen-only mode and retrying every %.1fs",
            args.camera,
            CAMERA_RETRY_SECONDS,
        )

    logger.info("fusion started, state=%s", args.state_file)
    last_publish = 0.0
    last_direct_fall_event = 0.0
    emotion_candidate = "unknown"
    emotion_candidate_count = 0

    try:
        while player.is_running:
            now = time.time()
            if cap is None:
                if now >= next_camera_retry:
                    cap = _open_camera(args.camera)
                    next_camera_retry = now + CAMERA_RETRY_SECONDS
                    if cap is not None:
                        logger.info("camera connected: %s", args.camera)
                    else:
                        logger.debug("camera still unavailable: %s", args.camera)

                robot_state.vision = {
                    "camera_available": False,
                    "camera_error": f"cannot open camera: {args.camera}",
                    "face_detected": False,
                    "face_source": "none",
                    "low_light": False,
                    "ts": now,
                }
                robot_state.emotion = Signal()
                robot_state.action = Signal()
                if action_recognizer:
                    action_recognizer.reset()

                external_xiaozhi = load_external_xiaozhi_signal(store)
                if external_xiaozhi and external_xiaozhi.is_fresh(policy.xiaozhi_timeout):
                    robot_state.xiaozhi = external_xiaozhi

                robot_state.screen_override = Signal()
                external_screen_override = load_external_screen_override_signal(store)
                if (
                    external_screen_override
                    and external_screen_override.name != "unknown"
                    and external_screen_override.is_fresh(policy.screen_override_timeout)
                ):
                    robot_state.screen_override = external_screen_override
                lan_screen_override = lan_screen_controller.signal(now)
                if lan_screen_override:
                    robot_state.screen_override = lan_screen_override

                robot_state = demo_event_controller.apply(robot_state, now)
                robot_state = policy.decide(robot_state)
                if player.current_emotion != robot_state.target_emote:
                    logger.info(
                        "screen emote switch: %s -> %s (%s)",
                        player.current_emotion,
                        robot_state.target_emote,
                        robot_state.reason,
                    )
                    player.play_emotion(robot_state.target_emote, repeat=True)

                if now - last_publish > 0.2:
                    store.publish(robot_state)
                    last_publish = now

                time.sleep(CAMERA_MISSING_LOOP_SLEEP)
                continue

            ret, frame = cap.read()
            if not ret:
                logger.warning("camera read failed; entering screen-only mode")
                cap.release()
                cap = None
                next_camera_retry = now + CAMERA_RETRY_SECONDS
                time.sleep(CAMERA_MISSING_LOOP_SLEEP)
                continue
            if streamer:
                streamer.update(frame)

            now = time.time()
            robot_state.vision = {"camera_available": True}
            gray_for_light = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            brightness_mean = float(gray_for_light.mean())
            dark_ratio = float((gray_for_light < 30).mean())
            low_light = (
                brightness_mean < LOW_LIGHT_MEAN_THRESHOLD
                or dark_ratio > LOW_LIGHT_DARK_RATIO_THRESHOLD
            )
            robot_state.vision.update({
                "brightness_mean": brightness_mean,
                "dark_ratio": dark_ratio,
                "low_light": low_light,
                "ts": now,
            })

            pose = None
            if not low_light and pose_estimator:
                pose = pose_estimator.estimate(frame)

            if emotion_engine and face_detector:
                gray = gray_for_light
                face_box = None if low_light else face_detector.detect(gray, min_size=EMOTION_FACE_DETECT_MIN_SIZE)
                face_source = "haar"
                if face_box is None:
                    face_box = _pose_face_box(pose, frame.shape)
                    face_source = "pose" if face_box is not None else "none"
                if face_box is not None:
                    face_ratio, blur_var = _face_quality_metrics(gray, face_box)
                    robot_state.vision["face_detected"] = True
                    robot_state.vision["face_source"] = face_source
                    robot_state.vision["face_box"] = [int(x) for x in face_box]
                    robot_state.vision["face_ratio"] = face_ratio
                    robot_state.vision["face_blur"] = blur_var
                    robot_state.vision["face_quality_ok"] = bool(
                        face_ratio >= EMOTION_MIN_FACE_RATIO
                        and blur_var >= EMOTION_MIN_BLUR_VARIANCE
                    )
                else:
                    robot_state.vision["face_detected"] = False
                    robot_state.vision["face_source"] = "none"
                    robot_state.vision["face_box"] = None
                    robot_state.vision["face_ratio"] = 0.0
                    robot_state.vision["face_blur"] = 0.0
                    robot_state.vision["face_quality_ok"] = False
                if face_box is not None and _face_quality_ok(gray, face_box):
                    face_boxes = _face_box_variants(face_box, face_source, frame.shape)
                    classification = _classify_emotion(emotion_engine, gray, face_boxes, face_source)
                    if classification:
                        emotion_name = classification["name"]
                        required_confidence = _emotion_threshold(
                            face_source,
                            emotion_name,
                            float(args.emotion_confidence),
                        )
                        robot_state.vision["raw_emotion_label"] = emotion_name
                        robot_state.vision["raw_emotion_confidence"] = float(classification["confidence"])
                        robot_state.vision["raw_emotion_margin"] = float(classification["margin"])
                        robot_state.vision["raw_emotion_margin_ok"] = bool(
                            classification["margin"] >= _emotion_margin_threshold(emotion_name)
                        )
                        robot_state.vision["raw_emotion_probabilities"] = {
                            EMOTIONS_EN[index]: float(probability)
                            for index, probability in enumerate(classification["probs"])
                            if index < len(EMOTIONS_EN)
                        }
                        robot_state.vision["emotion_required_confidence"] = required_confidence
                        robot_state.vision["emotion_vote_count"] = int(classification["vote_count"])
                        robot_state.vision["emotion_variant_count"] = int(classification["variant_count"])

                    publishable = _emotion_publishable(
                        classification,
                        face_source,
                        float(args.emotion_confidence),
                    )
                    if not publishable and _neutral_fallback(classification, face_source):
                        emotion_name = "neutral"
                        classification["confidence"] = EMOTION_NEUTRAL_FALLBACK_CONFIDENCE
                        publishable = True
                        robot_state.vision["emotion_suppressed"] = "negative_to_neutral"

                    if publishable:
                        if emotion_name == emotion_candidate:
                            emotion_candidate_count += 1
                        else:
                            emotion_candidate = emotion_name
                            emotion_candidate_count = 1
                        if emotion_candidate_count >= _required_stable_frames(face_source, emotion_name):
                            robot_state.emotion = Signal(
                                emotion_name,
                                float(classification["confidence"]),
                                now,
                            )
                        if robot_state.vision.get("emotion_suppressed") != "negative_to_neutral":
                            robot_state.vision["emotion_suppressed"] = None
                    else:
                        emotion_candidate_count = max(0, emotion_candidate_count - 1)
                        if classification:
                            robot_state.vision["emotion_suppressed"] = "quality_or_confidence_gate"
                        if robot_state.emotion.is_fresh(EMOTION_STALE_CLEAR_SECONDS) is False:
                            robot_state.emotion = Signal()
                else:
                    emotion_candidate = "unknown"
                    emotion_candidate_count = 0
                    if robot_state.emotion.is_fresh(EMOTION_STALE_CLEAR_SECONDS) is False:
                        robot_state.emotion = Signal()

            if low_light:
                robot_state.action = Signal()
                if action_recognizer:
                    action_recognizer.reset()
            elif pose_estimator and action_recognizer:
                action = action_recognizer.predict(pose)
                if action.action != "unknown" and action.confidence >= args.pose_confidence:
                    robot_state.action = Signal(action.action, float(action.confidence), now)

            external_xiaozhi = load_external_xiaozhi_signal(store)
            if external_xiaozhi and external_xiaozhi.is_fresh(policy.xiaozhi_timeout):
                robot_state.xiaozhi = external_xiaozhi

            robot_state.screen_override = Signal()
            external_screen_override = load_external_screen_override_signal(store)
            if (
                external_screen_override
                and external_screen_override.name != "unknown"
                and external_screen_override.is_fresh(policy.screen_override_timeout)
            ):
                robot_state.screen_override = external_screen_override
            lan_screen_override = lan_screen_controller.signal(now)
            if lan_screen_override:
                robot_state.screen_override = lan_screen_override

            robot_state = demo_event_controller.apply(robot_state, now)
            robot_state = policy.decide(robot_state)
            if (
                robot_state.action.name == "falling"
                and robot_state.action.confidence >= policy.FALLING_MIN_CONFIDENCE
                and robot_state.action.is_fresh(policy.action_timeout)
                and not robot_state.vision.get("low_light", False)
                and now - last_direct_fall_event >= 8.0
            ):
                event = ProactiveEvent(ProactiveEvent.FALL_DETECTED, robot_state.action.confidence)
                store.publish_proactive_event(event)
                last_direct_fall_event = now
                if care_engine:
                    care_engine._last_trigger[ProactiveEvent.FALL_DETECTED] = now
                logger.info("🌟 direct fall proactive event: confidence=%.2f", robot_state.action.confidence)

            if player.current_emotion != robot_state.target_emote:
                logger.info(
                    "screen emote switch: %s -> %s (%s)",
                    player.current_emotion,
                    robot_state.target_emote,
                    robot_state.reason,
                )
                player.play_emotion(robot_state.target_emote, repeat=True)

            if now - last_publish > 0.2:
                store.publish(robot_state)
                last_publish = now

            if args.debug_view:
                cv2.imshow("RDK Robot Fusion Camera", frame)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    break

            loop_sleep = max(0.0, getattr(args, "loop_sleep", 0.03))
            if low_light:
                loop_sleep = max(loop_sleep, LOW_LIGHT_LOOP_SLEEP)
            time.sleep(loop_sleep)

    except KeyboardInterrupt:
        logger.info("interrupted")
    finally:
        if cap is not None:
            cap.release()
        if args.debug_view:
            cv2.destroyWindow("RDK Robot Fusion Camera")
        if streamer:
            streamer.stop()
        player.stop_render()
        if care_engine:
            care_engine.stop()
        store.publish(robot_state)
        logger.info("fusion stopped")


if __name__ == "__main__":
    main()
