import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import cv2
import numpy as np
import requests

from backend.core import config
from backend.services.pose_gesture_logic import (
    GestureDecision,
    PoseGestureTracker,
    TrackedPersonPose,
)
from backend.services.vision_detection_handoff import vision_detection_handoff


def _iter_mjpeg_jpegs(stream_resp: Any, chunk_size: int = 4096) -> Iterator[bytes]:
    """Yield raw JPEG payloads (`\\xff\\xd8`..`\\xff\\xd9`) from an MJPEG HTTP stream."""
    buf = bytearray()
    for chunk in stream_resp.iter_content(chunk_size=chunk_size):
        if not chunk:
            continue
        buf.extend(chunk)
        while True:
            start = buf.find(b"\xff\xd8")
            if start == -1:
                if len(buf) > 1:
                    del buf[:-1]
                break
            end = buf.find(b"\xff\xd9", start + 2)
            if end == -1:
                if start > 0:
                    del buf[:start]
                break
            jpg = bytes(buf[start : end + 2])
            del buf[: end + 2]
            yield jpg


class _LatestFrameBuffer:
    """Single-slot thread-safe frame buffer that always drops stale MJPEG frames."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._frame: Optional[np.ndarray] = None
        self._seq: int = 0
        self._closed: bool = False

    def put(self, frame: np.ndarray) -> None:
        with self._cond:
            self._frame = frame
            self._seq += 1
            self._cond.notify_all()

    def get_newer(self, last_seq: int, timeout_s: float = 0.5) -> Tuple[Optional[np.ndarray], int]:
        with self._cond:
            if self._seq == last_seq and not self._closed:
                self._cond.wait(timeout=timeout_s)
            if self._seq == last_seq:
                return None, last_seq
            return self._frame, self._seq

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()


class CameraGestureService:
    """Watches a tablet MJPEG camera stream using YOLO11-Pose + ByteTrack (1 m–10 m)."""

    FRAME_WIDTH = 160
    FRAME_HEIGHT = 120
    MOTION_DIFF_THRESHOLD = 22
    UPPER_ROW_START = 5
    UPPER_ROW_END = 65
    LOWER_ROW_START = 72
    LOWER_ROW_END = 115
    MIN_UPPER_SKIN_ACTIVE = 18
    MAX_LOWER_ACTIVE = 250
    MAX_TOTAL_ACTIVE = 4500
    CONSECUTIVE_HITS_REQUIRED = 3
    SUMMON_COOLDOWN_S = 8.0
    RECONNECT_DELAY_S = 1.0

    def __init__(
        self,
        on_summon: Optional[Callable[[float], None]] = None,
        model_name: Optional[str] = None,
        imgsz: Optional[int] = None,
        min_box_height_px: Optional[float] = None,
        hfov_deg: Optional[float] = None,
        device: Optional[str] = None,
        allow_legacy_fallback: Optional[bool] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._stop_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._on_summon: Optional[Callable[[float], None]] = on_summon

        self._model_name: str = model_name or config.GESTURE_POSE_MODEL
        self._imgsz: int = int(imgsz if imgsz is not None else config.GESTURE_IMGSZ)
        self._requested_device: str = (device or config.GESTURE_DEVICE).strip().lower() or "auto"
        self._allow_legacy_fallback: bool = (
            config.GESTURE_ALLOW_LEGACY_FALLBACK
            if allow_legacy_fallback is None
            else bool(allow_legacy_fallback)
        )
        self._gesture_tracker = PoseGestureTracker(
            min_box_height_px=min_box_height_px if min_box_height_px is not None else config.GESTURE_MIN_BOX_HEIGHT_PX,
            hfov_deg=hfov_deg if hfov_deg is not None else config.GESTURE_HFOV_DEG,
            invert_bearing=config.GESTURE_INVERT_BEARING,
        )

        self._stream_url: Optional[str] = None
        self._watching: bool = False
        self._summoned: bool = False
        self._last_summon_bearing_deg: Optional[float] = None
        self._last_summon_at: Optional[float] = None
        self._last_summon_action: Optional[str] = None
        self._last_summon_distance_m: Optional[float] = None
        self._last_summon_track_id: Optional[int] = None
        self._last_summon_monotonic: float = -self.SUMMON_COOLDOWN_S
        self._last_error: Optional[str] = None

        self._engine: str = "uninitialized"
        self._resolved_device: str = self._requested_device
        self._fps: float = 0.0
        self._people_detected: int = 0
        self._summon_state: str = "idle"
        self._target_pose: Optional[Dict[str, float]] = None
        self._mp_hands: Any = None
        self._mp_hands_checked: bool = False
        self._last_handoff_at: float = 0.0

    def set_on_summon(self, callback: Optional[Callable[[float], None]]) -> None:
        """Register or replace the callback invoked with `bearing_deg` on summon."""
        with self._lock:
            self._on_summon = callback

    def register_stream(self, stream_url: str, auto_start: bool = True) -> Dict[str, Any]:
        clean = (stream_url or "").strip()
        if not clean:
            raise ValueError("stream_url must not be empty")
        parsed = urlparse(clean)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError("stream_url must be a valid http:// or https:// URL")
        self.stop_watching()
        with self._lock:
            self._stream_url = clean
            self._last_error = None
        if auto_start:
            return self.start_watching()
        return self.get_status()

    def start_watching(self) -> Dict[str, Any]:
        with self._lock:
            if not self._stream_url:
                raise ValueError("No tablet camera stream URL registered")
            if self._watching and self._thread and self._thread.is_alive():
                return self._snapshot_status_locked()
            self._gesture_tracker.reset()
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._watching = True
            self._last_error = None
            stream_url = self._stream_url
            thread = threading.Thread(
                target=self._watch_loop,
                args=(stream_url, stop_event),
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self._snapshot_status_locked()

    def stop_watching(self) -> Dict[str, Any]:
        thread_to_join: Optional[threading.Thread] = None
        with self._lock:
            if self._stop_event is not None:
                self._stop_event.set()
            self._stop_event = None
            self._watching = False
            thread_to_join = self._thread
            self._thread = None
        if thread_to_join and thread_to_join.is_alive():
            thread_to_join.join(timeout=1.5)
        return self.get_status()

    def set_summon_state(
        self,
        state: str,
        target_pose: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """Update summon lifecycle state: 'idle' | 'approaching' | 'arrived'."""
        with self._lock:
            self._summon_state = state
            if target_pose is not None:
                self._target_pose = dict(target_pose)
            elif state == "idle":
                self._target_pose = None
            return self._snapshot_status_locked()

    def acknowledge_summon(self) -> Dict[str, Any]:
        with self._lock:
            self._summoned = False
            self._summon_state = "idle"
            self._target_pose = None
            return self._snapshot_status_locked()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot_status_locked()

    def _snapshot_status_locked(self) -> Dict[str, Any]:
        return {
            "stream_url": self._stream_url,
            "watching": self._watching,
            "summoned": self._summoned,
            "last_summon_bearing_deg": self._last_summon_bearing_deg,
            "last_summon_at": self._last_summon_at,
            "last_error": self._last_error,
            "engine": self._engine,
            "model": self._model_name,
            "device": self._resolved_device,
            "fps": round(self._fps, 2),
            "people_detected": self._people_detected,
            "last_summon_action": self._last_summon_action,
            "last_summon_distance_m": self._last_summon_distance_m,
            "last_summon_track_id": self._last_summon_track_id,
            "summon_state": self._summon_state,
            "target_pose": dict(self._target_pose) if self._target_pose is not None else None,
        }

    def process_tracked_poses(
        self,
        poses: Sequence[TrackedPersonPose],
        frame_width: int,
        timestamp_s: float,
        frame_height: Optional[int] = None,
    ) -> Optional[GestureDecision]:
        """Run torso-relative gesture logic on tracked poses and fire summon on confirm."""
        with self._lock:
            self._people_detected = len(poses)
        if timestamp_s - self._last_handoff_at >= 0.5:
            self._last_handoff_at = timestamp_s
            vision_detection_handoff.record("human" if poses else None, source="yolo_pose")
        decision = self._gesture_tracker.update(
            poses,
            frame_width=frame_width,
            timestamp_s=timestamp_s,
            frame_height=frame_height,
        )
        if decision is not None:
            self._handle_detected_summon(
                decision.bearing_deg,
                action=decision.action,
                distance_m=decision.estimated_distance_m,
                track_id=decision.track_id,
            )
        return decision

    def _detect_close_palm_mediapipe(self, bgr_frame: np.ndarray) -> Optional[float]:
        """MediaPipe Tasks GestureRecognizer detector for a close-up palm (< 1.5 m).

        Uses the bundled `app/src/main/assets/gesture_recognizer.task` model so it works
        on MediaPipe 1.x with zero extra downloads. Returns bearing_deg when a close-up
        palm/hand fills >= 18% of the frame, else None.
        """
        if not self._mp_hands_checked:
            self._mp_hands_checked = True
            try:
                from pathlib import Path
                import mediapipe as mp  # type: ignore
                from mediapipe.tasks import python as mp_python  # type: ignore
                from mediapipe.tasks.python import vision as mp_vision  # type: ignore

                repo_root = Path(__file__).resolve().parents[3]
                task_path = repo_root / "app" / "src" / "main" / "assets" / "gesture_recognizer.task"
                if not task_path.exists():
                    self._mp_hands = None
                else:
                    opts = mp_vision.GestureRecognizerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(task_path)),
                        num_hands=1,
                        min_hand_detection_confidence=0.60,
                    )
                    self._mp_hands = (mp, mp_vision.GestureRecognizer.create_from_options(opts))
            except Exception:
                self._mp_hands = None
        if self._mp_hands is None or bgr_frame is None or bgr_frame.size == 0:
            return None
        try:
            mp, recognizer = self._mp_hands
            rgb = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            res = recognizer.recognize(mp_img)
            if not res.hand_landmarks:
                return None
            lms = res.hand_landmarks[0]
            xs = [lm.x for lm in lms]
            ys = [lm.y for lm in lms]
            span = max(max(xs) - min(xs), max(ys) - min(ys))
            # Only treat as a very-close (< 1.5m) palm when hand fills >= 18% of frame
            if span < 0.18:
                return None
            # Prefer Open_Palm / Victory / Thumb_Up, or accept any very large hand (>= 26% frame)
            top_name = ""
            if res.gestures and res.gestures[0]:
                top_name = str(res.gestures[0][0].category_name or "")
            if top_name not in ("Open_Palm", "Victory", "Thumb_Up", "") and span < 0.26:
                return None
            center_x_norm = max(0.0, min(1.0, sum(xs) / len(xs)))
            bearing_deg = ((0.5 - center_x_norm) / 0.5) * (config.GESTURE_HFOV_DEG / 2.0)
            if config.GESTURE_INVERT_BEARING:
                bearing_deg = -bearing_deg
            return float(bearing_deg)
        except Exception:
            return None

    def _load_pose_model(self) -> Tuple[Any, str, bool]:
        """Lazy-load Ultralytics YOLO11-Pose and resolve CUDA FP16 vs CPU."""
        import torch  # type: ignore
        from ultralytics import YOLO  # type: ignore

        if self._requested_device == "auto":
            resolved = "cuda:0" if torch.cuda.is_available() else "cpu"
        else:
            resolved = self._requested_device
        use_half = resolved.startswith("cuda")
        model = YOLO(self._model_name)
        return model, resolved, use_half

    def _init_engine(self) -> Optional[Tuple[Any, str, bool]]:
        try:
            model, resolved, use_half = self._load_pose_model()
            with self._lock:
                self._engine = "yolo_pose"
                self._resolved_device = resolved
                self._last_error = None
            return model, resolved, use_half
        except Exception as exc:
            msg = f"YOLO11-Pose unavailable ({exc})"
            with self._lock:
                self._last_error = msg
                self._engine = "legacy_cv" if self._allow_legacy_fallback else "unavailable"
            return None

    @staticmethod
    def _extract_tracked_poses(result: Any, timestamp_s: float) -> List[TrackedPersonPose]:
        poses: List[TrackedPersonPose] = []
        boxes = getattr(result, "boxes", None)
        kps = getattr(result, "keypoints", None)
        if boxes is None or kps is None or len(boxes) == 0:
            return poses

        xyxy_arr = boxes.xyxy.cpu().numpy()
        ids_tensor = getattr(boxes, "id", None)
        ids_arr = ids_tensor.int().cpu().numpy() if ids_tensor is not None else np.arange(len(xyxy_arr))
        kp_data = kps.data.cpu().numpy()  # (N, 17, 3)

        for i in range(min(len(xyxy_arr), len(kp_data))):
            x1, y1, x2, y2 = [float(v) for v in xyxy_arr[i]]
            track_id = int(ids_arr[i])
            keypoints = [(float(pt[0]), float(pt[1]), float(pt[2])) for pt in kp_data[i]]
            poses.append(
                TrackedPersonPose(
                    track_id=track_id,
                    bbox_xyxy=(x1, y1, x2, y2),
                    keypoints=keypoints,
                    timestamp_s=timestamp_s,
                )
            )
        return poses

    @staticmethod
    def analyze_frame_for_raised_hand(
        bgr_frame: np.ndarray,
        prev_gray: Optional[np.ndarray],
    ) -> Tuple[Optional[float], np.ndarray]:
        """Legacy upper-band skin-tone motion detector (only used if opt-in fallback enabled)."""
        if bgr_frame is None or bgr_frame.size == 0:
            empty = np.zeros((CameraGestureService.FRAME_HEIGHT, CameraGestureService.FRAME_WIDTH), dtype=np.uint8)
            return None, empty

        small = cv2.resize(
            bgr_frame,
            (CameraGestureService.FRAME_WIDTH, CameraGestureService.FRAME_HEIGHT),
        )
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

        if prev_gray is None or prev_gray.shape != gray.shape:
            return None, gray

        diff = cv2.absdiff(gray, prev_gray)
        motion = diff >= CameraGestureService.MOTION_DIFF_THRESHOLD
        total_active = int(np.count_nonzero(motion))
        if total_active >= CameraGestureService.MAX_TOTAL_ACTIVE:
            return None, gray

        lower_active = int(
            np.count_nonzero(motion[CameraGestureService.LOWER_ROW_START : CameraGestureService.LOWER_ROW_END, :])
        )
        if lower_active > CameraGestureService.MAX_LOWER_ACTIVE:
            return None, gray

        ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
        cr = ycrcb[:, :, 1]
        cb = ycrcb[:, :, 2]
        skin = (cr >= 133) & (cr <= 175) & (cb >= 77) & (cb <= 127)

        upper_skin_mask = (
            motion[CameraGestureService.UPPER_ROW_START : CameraGestureService.UPPER_ROW_END, :]
            & skin[CameraGestureService.UPPER_ROW_START : CameraGestureService.UPPER_ROW_END, :]
        )
        upper_skin_active = int(np.count_nonzero(upper_skin_mask))
        if upper_skin_active < CameraGestureService.MIN_UPPER_SKIN_ACTIVE:
            return None, gray

        _, xs = np.nonzero(upper_skin_mask)
        avg_x = float(np.mean(xs)) / float(CameraGestureService.FRAME_WIDTH)
        bearing_deg = ((0.5 - avg_x) / 0.5) * 30.0
        return float(bearing_deg), gray

    def _mjpeg_reader_loop(
        self,
        stream_url: str,
        stop_event: threading.Event,
        frame_buf: _LatestFrameBuffer,
    ) -> None:
        while not stop_event.is_set():
            resp = None
            try:
                resp = requests.get(stream_url, stream=True, timeout=(3, 10))
                resp.raise_for_status()
                for jpg_bytes in _iter_mjpeg_jpegs(resp):
                    if stop_event.is_set():
                        break
                    arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
                    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if frame is not None:
                        frame_buf.put(frame)
            except Exception as exc:
                if not stop_event.is_set():
                    with self._lock:
                        self._last_error = str(exc)
            finally:
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass
            if not stop_event.is_set():
                stop_event.wait(self.RECONNECT_DELAY_S)
        frame_buf.close()

    def _watch_loop(self, stream_url: str, stop_event: threading.Event) -> None:
        loaded = self._init_engine()
        if loaded is None and not self._allow_legacy_fallback:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._watching = False
            return

        frame_buf = _LatestFrameBuffer()
        reader = threading.Thread(
            target=self._mjpeg_reader_loop,
            args=(stream_url, stop_event, frame_buf),
            daemon=True,
        )
        reader.start()

        last_seq = 0
        prev_gray: Optional[np.ndarray] = None
        consecutive_hits = 0
        fps_start = time.monotonic()
        fps_frames = 0

        try:
            while not stop_event.is_set():
                frame, new_seq = frame_buf.get_newer(last_seq, timeout_s=0.5)
                if frame is None or new_seq == last_seq:
                    continue
                last_seq = new_seq
                now_mono = time.monotonic()

                if loaded is not None:
                    model, resolved_device, use_half = loaded
                    try:
                        results = model.track(
                            frame,
                            persist=True,
                            tracker="bytetrack.yaml",
                            imgsz=self._imgsz,
                            conf=0.30,
                            classes=[0],
                            device=resolved_device,
                            half=use_half,
                            verbose=False,
                        )
                        poses = (
                            self._extract_tracked_poses(results[0], now_mono)
                            if results
                            else []
                        )
                        decision = self.process_tracked_poses(
                            poses,
                            frame_width=frame.shape[1],
                            timestamp_s=now_mono,
                            frame_height=frame.shape[0],
                        )
                        if decision is None and self.get_status().get("summon_state") == "idle":
                            palm_bearing = self._detect_close_palm_mediapipe(frame)
                            if palm_bearing is not None:
                                self._handle_detected_summon(
                                    palm_bearing,
                                    action="close_palm",
                                    distance_m=1.0,
                                )
                    except Exception as exc:
                        with self._lock:
                            self._last_error = f"Pose tracking error: {exc}"
                else:
                    bearing_deg, prev_gray = self.analyze_frame_for_raised_hand(frame, prev_gray)
                    if bearing_deg is not None:
                        consecutive_hits += 1
                        if consecutive_hits >= self.CONSECUTIVE_HITS_REQUIRED:
                            consecutive_hits = 0
                            self._handle_detected_summon(bearing_deg, action="legacy_raise_hand")
                    else:
                        consecutive_hits = 0

                fps_frames += 1
                elapsed = time.monotonic() - fps_start
                if elapsed >= 1.0:
                    with self._lock:
                        self._fps = fps_frames / elapsed
                    fps_start = time.monotonic()
                    fps_frames = 0
        finally:
            frame_buf.close()
            reader.join(timeout=1.5)
            with self._lock:
                if self._thread is threading.current_thread():
                    self._watching = False

    def _handle_detected_summon(
        self,
        bearing_deg: float,
        action: Optional[str] = None,
        distance_m: Optional[float] = None,
        track_id: Optional[int] = None,
    ) -> None:
        now_mono = time.monotonic()
        cb: Optional[Callable[[float], None]] = None
        with self._lock:
            if now_mono - self._last_summon_monotonic < self.SUMMON_COOLDOWN_S:
                return
            self._last_summon_monotonic = now_mono
            self._summoned = True
            self._last_summon_bearing_deg = float(bearing_deg)
            self._last_summon_at = time.time()
            self._last_summon_action = action
            self._last_summon_distance_m = float(distance_m) if distance_m is not None else None
            self._last_summon_track_id = int(track_id) if track_id is not None else None
            self._summon_state = "approaching"
            self._target_pose = None
            cb = self._on_summon

        if cb is not None:
            try:
                try:
                    cb(float(bearing_deg), distance_m=distance_m)
                except TypeError:
                    cb(float(bearing_deg))
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)


camera_gesture_service = CameraGestureService()
