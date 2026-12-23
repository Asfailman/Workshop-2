"""
Camera-Based Person & Obstacle Detection Service
------------------------------------------------
Uses the robot's built-in head camera stream (`ROBOT_CAMERA_URL`) to detect
people and obstacles within `OBSTACLE_STOP_DISTANCE_CM` (default 15 cm),
evaluate Left / Center / Right sector clearance, and recommend an alternative
detour direction when the center corridor is blocked.

Gracefully degrades when `cv2` / `ultralytics` are not installed, and supports
simulated obstacle injection for deterministic unit testing and simulation.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from backend.core.config import OBSTACLE_STOP_DISTANCE_CM, ROBOT_CAMERA_URL


@dataclass
class DetectedObstacle:
    label: str
    sector: str  # "left" | "center" | "right"
    distance_cm: float
    confidence: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ClearanceAssessment:
    center_blocked: bool
    left_clear: bool
    right_clear: bool
    nearest_distance_cm: Optional[float]
    nearest_label: Optional[str]
    recommended_turn: Optional[str]  # "left" | "right" | None
    obstacles: List[Dict[str, Any]]
    source: str  # "yolo" | "opencv_hog" | "simulated" | "no_camera"
    timestamp: float
    camera_healthy: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class VisionObstacleService:
    """Detects people and obstacles from the robot camera and recommends detours."""

    # Calibrated pinhole focal length (px) for 640x480 head camera (~1.45m high)
    DEFAULT_FOCAL_PX = 520.0
    REFERENCE_HEIGHTS_CM = {
        "person": 165.0,
        "chair": 80.0,
        "dining table": 75.0,
        "bench": 60.0,
        "backpack": 45.0,
        "suitcase": 65.0,
    }
    DEFAULT_OBJECT_HEIGHT_CM = 60.0

    def __init__(
        self,
        camera_url: str = ROBOT_CAMERA_URL,
        stop_threshold_cm: float = OBSTACLE_STOP_DISTANCE_CM,
    ):
        self.camera_url = camera_url
        self.stop_threshold_cm = float(stop_threshold_cm)
        self._lock = threading.RLock()
        self._yolo_model: Any = None
        self._yolo_checked = False
        self._hog: Any = None

        # Simulated/injected detections for testing without physical camera
        self._simulated_obstacles: Optional[List[DetectedObstacle]] = None
        self._last_assessment: Optional[ClearanceAssessment] = None

    def set_camera_url(self, url: str) -> None:
        with self._lock:
            self.camera_url = (url or "").strip()

    def inject_obstacles(self, obstacles: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
        """Inject simulated camera detections (or pass None to clear simulation)."""
        with self._lock:
            if obstacles is None:
                self._simulated_obstacles = None
            else:
                self._simulated_obstacles = [
                    DetectedObstacle(
                        label=str(o.get("label", "obstacle")),
                        sector=str(o.get("sector", "center")).lower(),
                        distance_cm=float(o.get("distance_cm", 10.0)),
                        confidence=float(o.get("confidence", 0.95)),
                    )
                    for o in obstacles
                ]
            return self.assess_clearance().to_dict()

    def _estimate_distance_cm(self, label: str, box_height_px: float) -> float:
        ref_h = self.REFERENCE_HEIGHTS_CM.get(label.lower(), self.DEFAULT_OBJECT_HEIGHT_CM)
        return round((ref_h * self.DEFAULT_FOCAL_PX) / max(float(box_height_px), 1.0), 1)

    @staticmethod
    def _sector_from_x(center_x: float, frame_width: int) -> str:
        ratio = center_x / max(float(frame_width), 1.0)
        if ratio < 0.33:
            return "left"
        if ratio > 0.67:
            return "right"
        return "center"

    def _build_assessment(
        self,
        detections: List[DetectedObstacle],
        stop_threshold_cm: float,
        source: str,
        camera_healthy: bool = True,
    ) -> ClearanceAssessment:
        center_hits = [
            d for d in detections
            if d.sector == "center" and d.distance_cm <= stop_threshold_cm
        ]
        left_blocked = any(
            d.sector == "left" and d.distance_cm <= stop_threshold_cm * 1.5
            for d in detections
        )
        right_blocked = any(
            d.sector == "right" and d.distance_cm <= stop_threshold_cm * 1.5
            for d in detections
        )

        center_blocked = len(center_hits) > 0
        left_clear = not left_blocked
        right_clear = not right_blocked

        nearest = min(center_hits, key=lambda d: d.distance_cm) if center_hits else (
            min(detections, key=lambda d: d.distance_cm) if detections else None
        )

        recommended_turn: Optional[str] = None
        if center_blocked:
            if right_clear and not left_clear:
                recommended_turn = "right"
            elif left_clear and not right_clear:
                recommended_turn = "left"
            elif left_clear and right_clear:
                # Prefer turning right by default when both sides are clear
                recommended_turn = "right"

        assessment = ClearanceAssessment(
            center_blocked=center_blocked,
            left_clear=left_clear,
            right_clear=right_clear,
            nearest_distance_cm=nearest.distance_cm if nearest else None,
            nearest_label=nearest.label if nearest else None,
            recommended_turn=recommended_turn,
            obstacles=[d.to_dict() for d in detections],
            source=source,
            timestamp=time.time(),
            camera_healthy=camera_healthy,
        )
        with self._lock:
            self._last_assessment = assessment
        return assessment

    def _load_yolo(self) -> Any:
        if self._yolo_checked:
            return self._yolo_model
        self._yolo_checked = True
        try:
            from ultralytics import YOLO  # type: ignore

            self._yolo_model = YOLO("yolov8n.pt")
        except Exception:
            self._yolo_model = None
        return self._yolo_model

    def detect_from_frame(
        self,
        frame: Any,
        stop_threshold_cm: Optional[float] = None,
    ) -> ClearanceAssessment:
        """Run person/obstacle detection on an OpenCV BGR frame."""
        threshold = float(stop_threshold_cm or self.stop_threshold_cm)
        height, width = frame.shape[:2]
        detections: List[DetectedObstacle] = []

        yolo = self._load_yolo()
        if yolo is not None:
            results = yolo(frame, verbose=False)
            for res in results:
                names = getattr(res, "names", {}) or {}
                for box in getattr(res, "boxes", []) or []:
                    cls_id = int(box.cls[0])
                    label = str(names.get(cls_id, "obstacle"))
                    conf = float(box.conf[0])
                    if conf < 0.35:
                        continue
                    x1, y1, x2, y2 = [float(v) for v in box.xyxy[0]]
                    cx = (x1 + x2) / 2.0
                    box_h = max(1.0, y2 - y1)
                    dist_cm = self._estimate_distance_cm(label, box_h)
                    detections.append(
                        DetectedObstacle(
                            label=label,
                            sector=self._sector_from_x(cx, width),
                            distance_cm=dist_cm,
                            confidence=round(conf, 3),
                        )
                    )
            return self._build_assessment(detections, threshold, source="yolo")

        # OpenCV HOG + edge-density fallback when YOLO is not installed
        import cv2  # type: ignore

        if self._hog is None:
            hog = cv2.HOGDescriptor()
            hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
            self._hog = hog

        rects, weights = self._hog.detectMultiScale(frame, winStride=(8, 8), padding=(8, 8), scale=1.05)
        for (x, y, w, h), weight in zip(rects, weights):
            conf = float(weight)
            if conf < 0.3:
                continue
            cx = x + w / 2.0
            detections.append(
                DetectedObstacle(
                    label="person",
                    sector=self._sector_from_x(cx, width),
                    distance_cm=self._estimate_distance_cm("person", float(h)),
                    confidence=round(min(1.0, conf), 3),
                )
            )

        return self._build_assessment(detections, threshold, source="opencv_hog")

    def assess_clearance(
        self,
        stop_threshold_cm: Optional[float] = None,
    ) -> ClearanceAssessment:
        """Assess current forward/left/right clearance from simulated or live camera."""
        threshold = float(stop_threshold_cm or self.stop_threshold_cm)
        with self._lock:
            sim = list(self._simulated_obstacles) if self._simulated_obstacles is not None else None
            cam_url = self.camera_url

        if sim is not None:
            return self._build_assessment(sim, threshold, source="simulated")

        if not cam_url:
            return self._build_assessment([], threshold, source="no_camera")

        try:
            import cv2  # type: ignore

            source: Any = int(cam_url) if cam_url.isdigit() else cam_url
            cap = cv2.VideoCapture(source)
            try:
                ok, frame = cap.read()
            finally:
                cap.release()
            if not ok or frame is None:
                return self._build_assessment([], threshold, source="no_camera", camera_healthy=False)
            return self.detect_from_frame(frame, stop_threshold_cm=threshold)
        except Exception:
            return self._build_assessment([], threshold, source="no_camera", camera_healthy=False)

    def get_last_status(self) -> Dict[str, Any]:
        with self._lock:
            if self._last_assessment is None:
                return {
                    "camera_url": self.camera_url,
                    "stop_threshold_cm": self.stop_threshold_cm,
                    "last_assessment": None,
                }
            return {
                "camera_url": self.camera_url,
                "stop_threshold_cm": self.stop_threshold_cm,
                "last_assessment": self._last_assessment.to_dict(),
            }


vision_obstacle_service = VisionObstacleService()
