#!/usr/bin/env python3
"""RDK X3 / RDK 系列兼容 Emote Animation Player - inspired by esp_emote_gen_player"""
import json, time, threading, logging, glob as glob_mod, subprocess
from collections import OrderedDict
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, Callable, List, Tuple
import cv2
import numpy as np

logger = logging.getLogger("emote_player")
EMOTE_DEFAULT_FPS = 25
EMOTE_DEFAULT_WIDTH = 800
EMOTE_DEFAULT_HEIGHT = 480
WATERMARK_MASK_HEIGHT = 44
WHITE_BG_THRESHOLD = 245
LOTTIE_RENDER_SCALE = 0.4
LOTTIE_TARGET_FPS = 15
LOTTIE_CACHE_LIMIT_BYTES = 128 * 1024 * 1024

def _rgba_to_bgra(arr: np.ndarray) -> np.ndarray:
    """Keep alpha from Lottie frames so transparent areas can be composited later."""
    if arr.ndim == 3 and arr.shape[2] == 4:
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGRA)
    if arr.ndim == 3 and arr.shape[2] == 3:
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    return arr

def _border_connected_white_mask(frame_bgr: np.ndarray, threshold: int = WHITE_BG_THRESHOLD) -> Optional[np.ndarray]:
    """Find near-white background connected to image borders, without removing enclosed whites."""
    if frame_bgr.ndim != 3 or frame_bgr.shape[2] < 3:
        return None
    white = np.all(frame_bgr[:, :, :3] >= threshold, axis=2).astype(np.uint8)
    if int(white[0, :].sum() + white[-1, :].sum() + white[:, 0].sum() + white[:, -1].sum()) == 0:
        return None
    h, w = white.shape
    mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
    filled = white.copy()
    for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if filled[y, x]:
            cv2.floodFill(filled, mask, (x, y), 2)
    bg = filled == 2
    if bg.mean() < 0.05:
        return None
    return bg

def _prepare_display_frame(frame: np.ndarray) -> np.ndarray:
    """Normalize frames for black-screen display and suppress GIF white backdrops."""
    if frame is None:
        return frame
    if frame.ndim != 3:
        return frame
    if frame.shape[2] == 4:
        # Some renderers put white RGB under fully transparent pixels. Force those
        # pixels to black while preserving alpha for the final composite.
        transparent = frame[:, :, 3] <= 2
        if np.any(transparent):
            frame = frame.copy()
            frame[:, :, :3][transparent] = 0
        return frame
    if frame.shape[2] == 3:
        bg = _border_connected_white_mask(frame)
        if bg is not None:
            frame = frame.copy()
            frame[bg] = 0
        return frame
    return frame

@dataclass
class EmoteIndexEntry:
    name: str
    file: str
    category: str = ""
    valence: int = 0
    arousal: int = 0
    description: str = ""

class LottieRenderer:
    def __init__(self):
        self._frames: List[np.ndarray] = []
        self._pos = 0
        self._loop = True
        self._fps = EMOTE_DEFAULT_FPS
        self._cache = OrderedDict()
        self._cache_bytes = 0

    def _cache_get(self, key):
        cached = self._cache.pop(key, None)
        if cached is None:
            return None
        self._cache[key] = cached
        return cached

    def _cache_put(self, key, frames, fps):
        frame_bytes = sum(frame.nbytes for frame in frames)
        if frame_bytes > LOTTIE_CACHE_LIMIT_BYTES:
            return
        previous = self._cache.pop(key, None)
        if previous is not None:
            self._cache_bytes -= previous[2]
        while self._cache and self._cache_bytes + frame_bytes > LOTTIE_CACHE_LIMIT_BYTES:
            _, evicted = self._cache.popitem(last=False)
            self._cache_bytes -= evicted[2]
        self._cache[key] = (frames, fps, frame_bytes)
        self._cache_bytes += frame_bytes

    def load_json(self, json_path: Path, width=EMOTE_DEFAULT_WIDTH, height=EMOTE_DEFAULT_HEIGHT) -> bool:
        if not json_path.exists():
            return False
        render_width = max(160, int(round(width * LOTTIE_RENDER_SCALE)))
        render_height = max(96, int(round(height * LOTTIE_RENDER_SCALE)))
        cache_key = (
            str(json_path.resolve()),
            json_path.stat().st_mtime_ns,
            render_width,
            render_height,
            LOTTIE_TARGET_FPS,
        )
        cached = self._cache_get(cache_key)
        if cached is not None:
            self._frames, self._fps, _ = cached
            self._pos = 0
            logger.info("rlottie: cache hit (%d frames)", len(self._frames))
            return True

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        fps_data = max(1.0, float(data.get("fr", 60)))
        op = float(data.get("op", 60))
        ip = float(data.get("ip", 0))
        total_frames = max(1, int(round(op - ip)))
        duration_seconds = total_frames / fps_data
        render_count = max(1, int(round(duration_seconds * LOTTIE_TARGET_FPS)))
        frame_indices = np.linspace(0, total_frames - 1, render_count)
        frame_indices = list(dict.fromkeys(int(round(index)) for index in frame_indices))
        self._fps = max(1, int(round(len(frame_indices) / max(duration_seconds, 1e-3))))
        frames = []
        self._pos = 0
        started = time.perf_counter()
        try:
            try:
                import rlottie
                anim = rlottie.LottieAnimation.from_data(json.dumps(data))
                for i in frame_indices:
                    frame = anim.get_frame(i, width=render_width, height=render_height)
                    arr = np.frombuffer(frame, dtype=np.uint8).reshape(render_height, render_width, 4)
                    frames.append(_prepare_display_frame(_rgba_to_bgra(arr)))
            except ImportError:
                from rlottie_python.rlottie_wrapper import LottieAnimation
                from PIL import Image
                anim = LottieAnimation.from_data(json.dumps(data))
                for i in frame_indices:
                    pil_img = anim.render_pillow_frame(i)
                    pil_img = pil_img.resize((render_width, render_height), Image.Resampling.LANCZOS)
                    if pil_img.mode == "RGBA":
                        arr = np.array(pil_img)
                        frames.append(_prepare_display_frame(_rgba_to_bgra(arr)))
                    else:
                        frames.append(_prepare_display_frame(np.array(pil_img.convert("RGB"))[:,:,::-1]))
            self._frames = frames
            self._cache_put(cache_key, self._frames, self._fps)
            logger.info(
                "rlottie: rendered %d/%d frames at %dx%d in %.2fs",
                len(self._frames),
                total_frames,
                render_width,
                render_height,
                time.perf_counter() - started,
            )
            return True
        except Exception as exc:
            logger.warning("rlottie not available: %s", exc)
            return False
    def get_frame(self, dt_s: float) -> Optional[np.ndarray]:
        if not self._frames:
            return None
        self._pos += max(0, int(dt_s * self._fps))
        if self._loop:
            self._pos %= len(self._frames)
        return self._frames[self._pos]
    def reset(self):
        self._pos = 0
    @property
    def is_finished(self) -> bool:
        return not self._loop and self._pos >= len(self._frames) - 1

class GIFRenderer:
    def __init__(self):
        self._frames: List[np.ndarray] = []
        self._loop = True
        self._fps = EMOTE_DEFAULT_FPS
        self._total = 0
        self._pos = 0
    def load(self, gif_path: Path) -> bool:
        self.release()
        if not gif_path.exists():
            return False
        try:
            from PIL import Image, ImageSequence
            img = Image.open(gif_path)
            durations = []
            for frame in ImageSequence.Iterator(img):
                durations.append(frame.info.get("duration", 0))
                arr = np.array(frame.convert("RGBA"))
                self._frames.append(_prepare_display_frame(_rgba_to_bgra(arr)))
        except Exception as e:
            logger.warning("GIF PIL load failed: %s", e)
            return False
        if not self._frames:
            return False
        self._total = len(self._frames)
        valid_durations = [d for d in durations if d and d > 0]
        if valid_durations:
            avg_ms = max(1.0, sum(valid_durations) / len(valid_durations))
            self._fps = max(1, min(60, int(round(1000.0 / avg_ms))))
        else:
            self._fps = EMOTE_DEFAULT_FPS
        self._pos = 0
        logger.info("GIF loaded: %s (%d frames, %d fps)", gif_path.name, self._total, self._fps)
        return True
    def get_frame(self, dt_s: float) -> Optional[np.ndarray]:
        if not self._frames:
            return None
        steps = max(1, int(dt_s * self._fps))
        self._pos += steps
        if self._loop:
            self._pos %= self._total
        elif self._pos >= self._total:
            self._pos = self._total - 1
        return self._frames[self._pos]
    def reset(self):
        self._pos = 0
    def release(self):
        self._frames.clear()
        self._pos = 0
        self._total = 0
    @property
    def is_finished(self) -> bool:
        return not self._loop and self._pos >= self._total - 1

class FrameSequenceRenderer:
    def __init__(self):
        self._frames: List[np.ndarray] = []
        self._fps = EMOTE_DEFAULT_FPS
        self._loop = True
        self._pos = 0
    def load(self, frames_dir: Path, fps=EMOTE_DEFAULT_FPS) -> bool:
        self._frames.clear()
        self._pos = 0
        self._fps = fps
        if not frames_dir.exists():
            return False
        for p in sorted(frames_dir.glob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
            if img is not None:
                self._frames.append(_prepare_display_frame(img))
        return len(self._frames) > 0
    def get_frame(self, dt_s: float) -> Optional[np.ndarray]:
        if not self._frames:
            return None
        self._pos += max(0, int(dt_s * self._fps))
        if self._loop:
            self._pos %= len(self._frames)
        return self._frames[self._pos]
    def reset(self):
        self._pos = 0
    @property
    def is_finished(self) -> bool:
        return not self._loop and self._pos >= len(self._frames) - 1

class EmotePlayer:
    """RDK X3 / RDK 系列兼容 Emote Animation Player.
    Mirrors esp_emote_gen_player API:
      load_manifest()    -> mount_assets()
      play_emotion()     -> anim_now_name()
      fade_to_emotion()  -> anim_fade_name()
      get_index_count()  -> get_index_count()
      get_index_entry()  -> get_index_entry()
    """
    def __init__(self, asset_dir="emote_assets",
                 backend="auto",
                 display_size=(EMOTE_DEFAULT_WIDTH, EMOTE_DEFAULT_HEIGHT)):
        self._asset_dir = Path(asset_dir)
        self._manifest: List[EmoteIndexEntry] = []
        self._current = None
        self._target = None
        self._pending_emotion = None
        self._fading = False
        self._repeat = True
        self._running = False
        self._display_size = display_size
        self._render_lottie = LottieRenderer()
        self._render_gif = GIFRenderer()
        self._render_frames = FrameSequenceRenderer()
        self._active_renderer = None
        self._backend = backend
        self._on_frame = None
        self._on_switch = None
        self._render_thread = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._last_frame_time = 0.0
        self._window_name = "RDK X3 / RDK 系列兼容 Emote Player"
        self._fullscreen = False
        self._unclutter_proc = None
        self._window_tuned = False

    def load_manifest(self, manifest_path=None) -> int:
        if manifest_path is None:
            manifest_path = str(self._asset_dir / "index.json")
        mpath = Path(manifest_path)
        if not mpath.exists():
            return 0
        with open(mpath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self._manifest = [EmoteIndexEntry(
            name=item["name"], file=item["file"],
            category=item.get("category",""),
            valence=item.get("valence",0),
            arousal=item.get("arousal",0),
            description=item.get("description","")
        ) for item in raw]
        return len(self._manifest)

    def get_index_count(self) -> int:
        return len(self._manifest)
    def get_index_entry(self, index: int) -> Optional[EmoteIndexEntry]:
        return self._manifest[index] if 0 <= index < len(self._manifest) else None
    def find_entry(self, name: str) -> Optional[EmoteIndexEntry]:
        for e in self._manifest:
            if e.name == name:
                return e
        return None

    def _find_gif(self, json_path: Path, name: str) -> Optional[Path]:
        """查找 GIF 文件: 先精确匹配, 再模糊匹配 name*.gif"""
        gf = json_path.with_suffix(".gif")
        if gf.exists():
            return gf
        # 模糊匹配: 在相同目录下找 name*.gif
        candidates = sorted(json_path.parent.glob(f"{name}*.gif"))
        if candidates:
            return candidates[0]
        # 再试全目录搜索
        candidates = sorted(json_path.parent.glob("*.gif"))
        if candidates:
            logger.warning("no exact GIF for '%s', using first available: %s", name, candidates[0].name)
            return candidates[0]
        return None

    def _load_animation(self, name: str) -> bool:
        entry = self.find_entry(name)
        if entry is None:
            return False
        fp = (self._asset_dir / entry.file).resolve()
        w, h = self._display_size

        # 1. 尝试 Lottie 后端
        if self._backend in ("auto", "lottie") and self._render_lottie.load_json(fp, w, h):
            self._active_renderer = self._render_lottie
            return True

        # 2. 尝试 GIF 后端 (精确+模糊匹配)
        gif_path = self._find_gif(fp, name)
        if gif_path is not None and self._render_gif.load(gif_path):
            self._active_renderer = self._render_gif
            return True

        # 3. 尝试帧序列
        fd = fp.with_suffix(".frames")
        if fd.exists() and self._render_frames.load(fd):
            self._active_renderer = self._render_frames
            return True

        logger.warning("cannot load animation: %s", name)
        return False

    def play_emotion(self, name: str, repeat=True) -> bool:
        if self.find_entry(name) is None:
            return False
        with self._lock:
            self._current = name
            self._target = None
            self._fading = False
            self._repeat = repeat
            self._pending_emotion = (name, repeat)
        return True

    def fade_to_emotion(self, name: str, repeat=True) -> bool:
        with self._lock:
            if self._current is None:
                return self.play_emotion(name, repeat)
            if self._current == name:
                return True
            self._target = name
            self._fading = True
            self._repeat = repeat
        return True

    def stop(self):
        with self._lock:
            self._current = None
            self._target = None
            self._fading = False
            self._pending_emotion = None
            self._active_renderer = None
            self._render_gif.release()

    def start(self, window_name="RDK X3 / RDK 系列兼容 Emote Player", fullscreen=False):
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._window_name = window_name
        self._fullscreen = fullscreen
        self._render_thread = threading.Thread(target=self._render_loop, daemon=True)
        self._render_thread.start()
        logger.info("render thread started")

    def stop_render(self):
        self._stop_event.set()
        self._running = False
        if self._render_thread:
            self._render_thread.join(timeout=2.0)
            self._render_thread = None
        cv2.destroyAllWindows()
        self._render_gif.release()
        if self._unclutter_proc:
            self._unclutter_proc.terminate()
            self._unclutter_proc = None
        logger.info("render thread stopped")

    def _start_cursor_hider(self):
        if self._unclutter_proc is not None:
            return
        try:
            self._unclutter_proc = subprocess.Popen(
                ["unclutter", "-idle", "0.1", "-root"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            logger.debug("cursor hider unavailable: %s", e)

    def _tune_window(self, w: int, h: int):
        try:
            cv2.resizeWindow(self._window_name, w, h)
            cv2.moveWindow(self._window_name, 0, 0)
            if self._fullscreen:
                cv2.setWindowProperty(self._window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
            if hasattr(cv2, "WND_PROP_TOPMOST"):
                cv2.setWindowProperty(self._window_name, cv2.WND_PROP_TOPMOST, 1)
        except Exception as e:
            logger.debug("opencv window tune failed: %s", e)

        try:
            ids = subprocess.check_output(
                ["xdotool", "search", "--name", self._window_name],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=1,
            ).strip().splitlines()
            if ids:
                wid = ids[-1]
                for cmd in (
                    ["xdotool", "windowactivate", wid],
                    ["xdotool", "windowraise", wid],
                    ["xdotool", "windowmove", wid, "0", "0"],
                    ["xdotool", "windowsize", wid, str(w), str(h)],
                ):
                    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1)
        except Exception as e:
            logger.debug("xdotool window tune failed: %s", e)

    def _render_loop(self):
        w, h = self._display_size
        cv2.namedWindow(self._window_name, cv2.WINDOW_NORMAL)
        if self._fullscreen:
            cv2.setWindowProperty(self._window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        self._start_cursor_hider()
        self._tune_window(w, h)
        # 纯黑背景
        static_bg = np.zeros((h, w, 3), dtype=np.uint8)
        canvas = static_bg.copy()
        tune_until = time.time() + 5.0
        while not self._stop_event.is_set():
            now = time.perf_counter()
            with self._lock:
                pending_emotion = self._pending_emotion
                self._pending_emotion = None
            if pending_emotion:
                pending_name, pending_repeat = pending_emotion
                loaded = self._load_animation(pending_name)
                with self._lock:
                    still_requested = self._current == pending_name
                    if loaded and self._active_renderer:
                        self._active_renderer.reset()
                        self._repeat = pending_repeat
                        self._last_frame_time = time.perf_counter()
                if loaded and still_requested and self._on_switch:
                    self._on_switch(pending_name)

            with self._lock:
                renderer = self._active_renderer
                fading = self._fading
            if renderer:
                dt = now - self._last_frame_time
                self._last_frame_time = now
                frame = renderer.get_frame(dt)
                if frame is not None:
                    # 保持宽高比缩放到合适尺寸，居中显示
                    fh, fw = frame.shape[:2]
                    scale = min(w / fw, h / fh)
                    nw, nh = int(fw * scale), int(fh * scale)
                    if (fw, fh) == (nw, nh):
                        frame_r = frame
                    else:
                        frame_r = cv2.resize(frame, (nw, nh))
                    x_off = (w - nw) // 2
                    y_off = (h - nh) // 2
                    if frame_r.shape[2] == 4:
                        canvas = static_bg.copy()
                        alpha = frame_r[:,:,3:].astype(np.float32) / 255.0
                        roi = (frame_r[:,:,:3].astype(np.float32) * alpha +
                               static_bg[y_off:y_off+nh, x_off:x_off+nw].astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
                        canvas[y_off:y_off+nh, x_off:x_off+nw] = roi
                    elif x_off == 0 and y_off == 0 and nw == w and nh == h:
                        canvas = frame_r.copy()
                    else:
                        canvas = static_bg.copy()
                        canvas[y_off:y_off+nh, x_off:x_off+nw] = frame_r
                elif not renderer:
                    # 无活跃渲染器时显示纯黑
                    canvas = static_bg.copy()
                if fading and renderer and renderer.is_finished:
                    with self._lock:
                        tgt = self._target
                    if tgt:
                        self.play_emotion(tgt, self._repeat)
            else:
                canvas = static_bg.copy()
            if WATERMARK_MASK_HEIGHT > 0:
                canvas[h - WATERMARK_MASK_HEIGHT:h, :] = 0
            cv2.imshow(self._window_name, canvas)
            if time.time() < tune_until:
                self._tune_window(w, h)
            if self._on_frame:
                self._on_frame(canvas)
            if cv2.waitKey(int(1000/EMOTE_DEFAULT_FPS)) & 0xFF in (27, ord("q")):
                self._stop_event.set()

    def set_frame_callback(self, cb):
        self._on_frame = cb
    def set_switch_callback(self, cb):
        self._on_switch = cb
    @property
    def current_emotion(self):
        return self._current
    @property
    def is_running(self):
        return self._running
    @property
    def manifest(self):
        return list(self._manifest)
