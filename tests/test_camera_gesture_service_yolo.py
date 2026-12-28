import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.services.camera_gesture_service import CameraGestureService  # noqa: E402
from backend.services.pose_gesture_logic import TrackedPersonPose  # noqa: E402


def _raised_pose(track_id: int, t: float, cx: float = 640.0) -> TrackedPersonPose:
    height = 200.0
    top_y = 180.0
    shoulder_w = height * 0.22
    shoulder_y = top_y + height * 0.18
    half_s = shoulder_w * 0.5
    kp = [(cx, shoulder_y, 0.9) for _ in range(17)]
    kp[0] = (cx, top_y + height * 0.08, 0.9)
    kp[5] = (cx - half_s, shoulder_y, 0.9)
    kp[6] = (cx + half_s, shoulder_y, 0.9)
    kp[7] = (cx - half_s, shoulder_y + 10.0, 0.9)
    kp[8] = (cx + half_s, shoulder_y - 16.0, 0.9)
    kp[9] = (cx - half_s, shoulder_y + 20.0, 0.9)
    kp[10] = (cx + half_s, shoulder_y - 40.0, 0.9)
    bbox = (cx - half_s * 1.3, top_y, cx + half_s * 1.3, top_y + height)
    return TrackedPersonPose(track_id=track_id, bbox_xyxy=bbox, keypoints=kp, timestamp_s=t)


class TestCameraGestureServiceYolo(unittest.TestCase):
    def test_status_includes_yolo_fields_and_legacy_keys(self) -> None:
        svc = CameraGestureService()
        status = svc.get_status()
        for key in (
            "stream_url",
            "watching",
            "summoned",
            "last_summon_bearing_deg",
            "last_summon_at",
            "last_error",
            "engine",
            "model",
            "device",
            "fps",
            "people_detected",
            "last_summon_action",
            "last_summon_distance_m",
            "last_summon_track_id",
        ):
            self.assertIn(key, status, f"Missing status key: {key}")

    def test_handle_detected_summon_records_action_distance_and_track_id(self) -> None:
        received = []
        svc = CameraGestureService(on_summon=lambda b: received.append(b))
        svc._handle_detected_summon(
            12.5,
            action="wave_summon",
            distance_m=4.2,
            track_id=7,
        )
        status = svc.get_status()
        self.assertTrue(status["summoned"])
        self.assertEqual(status["last_summon_bearing_deg"], 12.5)
        self.assertEqual(status["last_summon_action"], "wave_summon")
        self.assertEqual(status["last_summon_distance_m"], 4.2)
        self.assertEqual(status["last_summon_track_id"], 7)
        self.assertEqual(received, [12.5])

    def test_missing_ultralytics_sets_last_error_without_silent_fallback(self) -> None:
        svc = CameraGestureService(allow_legacy_fallback=False)
        with patch.object(svc, "_load_pose_model", side_effect=ImportError("No module named 'ultralytics'")):
            model = svc._init_engine()
        self.assertIsNone(model)
        status = svc.get_status()
        self.assertEqual(status["engine"], "unavailable")
        self.assertIsNotNone(status["last_error"])
        self.assertIn("ultralytics", status["last_error"])

    def test_legacy_fallback_only_used_when_flag_enabled(self) -> None:
        svc = CameraGestureService(allow_legacy_fallback=True)
        with patch.object(svc, "_load_pose_model", side_effect=ImportError("No module named 'ultralytics'")):
            model = svc._init_engine()
        self.assertIsNone(model)
        status = svc.get_status()
        self.assertEqual(status["engine"], "legacy_cv")
        self.assertIsNotNone(status["last_error"])

    def test_process_poses_triggers_on_summon_callback_with_cooldown(self) -> None:
        received = []
        svc = CameraGestureService(on_summon=lambda b: received.append(b))
        for i in range(6):
            svc.process_tracked_poses([_raised_pose(3, i * 0.1)], frame_width=1280, timestamp_s=i * 0.1)
        self.assertEqual(len(received), 1)
        self.assertEqual(svc.get_status()["people_detected"], 1)
        # Immediate repeat within cooldown must not re-fire
        for i in range(6, 12):
            svc.process_tracked_poses([_raised_pose(3, i * 0.1)], frame_width=1280, timestamp_s=i * 0.1)
        self.assertEqual(len(received), 1)


if __name__ == "__main__":
    unittest.main()
