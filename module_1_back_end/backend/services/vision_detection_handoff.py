"""In-memory handoff for camera human/obstacle category events."""

import threading
import time
from typing import Any, Dict, Optional


class VisionDetectionHandoff:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: Optional[Dict[str, Any]] = None

    def record(self, category: Optional[str], source: str = "webcam") -> Dict[str, Any]:
        if category not in (None, "human", "obstacle"):
            raise ValueError("category must be 'human', 'obstacle', or null")

        detection = {
            "category": category,
            "source": source,
            "timestamp": time.time(),
        }
        with self._lock:
            self._latest = detection
        return detection.copy()

    def latest(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._latest.copy() if self._latest is not None else None


vision_detection_handoff = VisionDetectionHandoff()
