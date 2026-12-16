import threading
import time
from typing import Any, Callable, Dict, Iterator, Optional, Tuple
from urllib.parse import urlparse

import cv2
import numpy as np
import requests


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


class CameraGestureService:
    """Watches a tablet MJPEG camera stream on the PC for intentional raised-hand gestures."""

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

    def __init__(self, on_summon: Optional[Callable[[float], None]] = None) -> None:
        self._lock = threading.Lock()
        self._stop_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._on_summon: Optional[Callable[[float], None]] = on_summon

        self._stream_url: Optional[str] = None
        self._watching: bool = False
        self._summoned: bool = False
        self._last_summon_bearing_deg: Optional[float] = None
        self._last_summon_at: Optional[float] = None
        self._last_summon_monotonic: float = -self.SUMMON_COOLDOWN_S
        self._last_error: Optional[str] = None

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

    def acknowledge_summon(self) -> Dict[str, Any]:
        with self._lock:
            self._summoned = False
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
        }

    @staticmethod
    def analyze_frame_for_raised_hand(
        bgr_frame: np.ndarray,
        prev_gray: Optional[np.ndarray],
    ) -> Tuple[Optional[float], np.ndarray]:
        """Detect upper-band skin-tone motion while rejecting walking/shake noise."""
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

    def _watch_loop(self, stream_url: str, stop_event: threading.Event) -> None:
        prev_gray: Optional[np.ndarray] = None
        consecutive_hits = 0

        while not stop_event.is_set():
            resp = None
            try:
                resp = requests.get(stream_url, stream=True, timeout=(3, 10))
                resp.raise_for_status()
                if not stop_event.is_set():
                    with self._lock:
                        if not stop_event.is_set():
                            self._last_error = None

                for jpg_bytes in _iter_mjpeg_jpegs(resp):
                    if stop_event.is_set():
                        break
                    arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
                    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if frame is None:
                        continue

                    bearing_deg, prev_gray = self.analyze_frame_for_raised_hand(frame, prev_gray)
                    if bearing_deg is not None:
                        consecutive_hits += 1
                        if consecutive_hits >= self.CONSECUTIVE_HITS_REQUIRED:
                            consecutive_hits = 0
                            self._handle_detected_summon(bearing_deg)
                    else:
                        consecutive_hits = 0
            except Exception as exc:
                if not stop_event.is_set():
                    with self._lock:
                        if not stop_event.is_set():
                            self._last_error = str(exc)
            finally:
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass

            if stop_event.is_set():
                break
            stop_event.wait(self.RECONNECT_DELAY_S)

        with self._lock:
            if self._thread is threading.current_thread():
                self._watching = False

    def _handle_detected_summon(self, bearing_deg: float) -> None:
        now_mono = time.monotonic()
        cb: Optional[Callable[[float], None]] = None
        with self._lock:
            if now_mono - self._last_summon_monotonic < self.SUMMON_COOLDOWN_S:
                return
            self._last_summon_monotonic = now_mono
            self._summoned = True
            self._last_summon_bearing_deg = float(bearing_deg)
            self._last_summon_at = time.time()
            cb = self._on_summon

        if cb is not None:
            try:
                cb(float(bearing_deg))
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)


camera_gesture_service = CameraGestureService()
