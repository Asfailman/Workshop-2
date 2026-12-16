import math
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.camera_gesture_service import (
    CameraGestureService,
    _iter_mjpeg_jpegs,
    camera_gesture_service,
)
from backend.services.reeman_loop_service import reeman_loop_service
from backend.services.robot_motion_service import robot_motion_service


def _make_blank_frame(width: int = 160, height: int = 120) -> np.ndarray:
    return np.zeros((height, width, 3), dtype=np.uint8)


def _skin_bgr() -> tuple[int, int, int]:
    # Converts to YCrCb [165, 160, 103] -> Cr in [133, 175], Cb in [77, 127]
    return (120, 150, 210)


class _FakeStreamResponse:
    def __init__(self, chunks):
        self._chunks = chunks
        self.closed = False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=4096):
        for chunk in self._chunks:
            yield chunk

    def close(self):
        self.closed = True


class TestCameraGestureService(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        camera_gesture_service.stop_watching()

    def tearDown(self):
        camera_gesture_service.stop_watching()

    def test_analyze_frame_detects_upper_skin_motion_and_computes_bearing(self):
        svc = CameraGestureService()
        blank = _make_blank_frame(320, 240)
        _, prev_gray = svc.analyze_frame_for_raised_hand(blank, None)
        self.assertEqual(prev_gray.shape, (120, 160))

        # Left-side raised hand in upper band (160x120 equivalent: y=15..45, x=20..40)
        left_frame = _make_blank_frame(160, 120)
        left_frame[15:45, 20:40] = _skin_bgr()
        bearing_left, _ = svc.analyze_frame_for_raised_hand(left_frame, prev_gray)
        self.assertIsNotNone(bearing_left)
        self.assertGreater(bearing_left, 10.0)
        self.assertLessEqual(bearing_left, 30.0)

        # Right-side raised hand in upper band
        right_frame = _make_blank_frame(160, 120)
        right_frame[15:45, 120:140] = _skin_bgr()
        bearing_right, _ = svc.analyze_frame_for_raised_hand(right_frame, prev_gray)
        self.assertIsNotNone(bearing_right)
        self.assertLess(bearing_right, -10.0)
        self.assertGreaterEqual(bearing_right, -30.0)

    def test_analyze_frame_rejects_non_skin_and_high_lower_motion_and_shake(self):
        svc = CameraGestureService()
        blank = _make_blank_frame(160, 120)
        _, prev_gray = svc.analyze_frame_for_raised_hand(blank, None)

        # Non-skin upper motion (pure gray -> Cr=128, Cb=128)
        non_skin = _make_blank_frame(160, 120)
        non_skin[15:45, 70:90] = (120, 120, 120)
        bearing, _ = svc.analyze_frame_for_raised_hand(non_skin, prev_gray)
        self.assertIsNone(bearing)

        # High lower-body walking motion (lower_active > 250) suppresses upper hand
        walking = _make_blank_frame(160, 120)
        walking[15:45, 70:90] = _skin_bgr()
        walking[75:110, 40:100] = (100, 100, 100)  # 35*60 = 2100 > 250, total < 4500
        bearing, _ = svc.analyze_frame_for_raised_hand(walking, prev_gray)
        self.assertIsNone(bearing)

        # Whole-frame camera shake (total_active >= 4500)
        shake = np.full((120, 160, 3), 80, dtype=np.uint8)
        shake[15:45, 70:90] = _skin_bgr()
        bearing, _ = svc.analyze_frame_for_raised_hand(shake, prev_gray)
        self.assertIsNone(bearing)

    def test_iter_mjpeg_jpegs_extracts_split_and_combined_frames(self):
        jpg1 = b"\xff\xd8FRAME1\xff\xd9"
        jpg2 = b"\xff\xd8FRAME2\xff\xd9"
        resp = _FakeStreamResponse(
            [
                b"--boundary\r\nContent-Type: image/jpeg\r\n\r\n" + jpg1[:5],
                jpg1[5:] + b"\r\n--boundary\r\n" + jpg2 + b"\r\n",
            ]
        )
        frames = list(_iter_mjpeg_jpegs(resp))
        self.assertEqual(frames, [jpg1, jpg2])

    def test_watcher_requires_three_consecutive_hits_and_triggers_callback(self):
        triggered = []
        done_event = threading.Event()

        def on_summon(bearing_deg: float):
            triggered.append(bearing_deg)
            done_event.set()

        svc = CameraGestureService(on_summon=on_summon)

        def encode_jpg(frame: np.ndarray) -> bytes:
            ok, buf = cv2.imencode(".jpg", frame)
            self.assertTrue(ok)
            return buf.tobytes()

        blank = _make_blank_frame(160, 120)
        hand1 = _make_blank_frame(160, 120)
        hand1[15:45, 10:30] = _skin_bgr()
        hand2 = _make_blank_frame(160, 120)
        hand2[15:45, 25:45] = _skin_bgr()
        hand3 = _make_blank_frame(160, 120)
        hand3[15:45, 40:60] = _skin_bgr()

        # Sequence: baseline, 2 hits then blank (resets streak -> no trigger),
        # then 3 consecutive moving-hand hits (-> trigger once!),
        # then 3 more within 8.0s cooldown (should not re-trigger).
        seq = [blank, hand1, hand2, blank, hand1, hand2, hand3, blank, hand1, hand2, hand3]
        raw_stream = b"".join(
            b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + encode_jpg(f) + b"\r\n"
            for f in seq
        )
        chunks = [raw_stream[i : i + 1024] for i in range(0, len(raw_stream), 1024)]

        call_count = 0

        def fake_get(url, stream=True, timeout=(3, 10)):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return _FakeStreamResponse(chunks)
            time.sleep(0.05)
            return _FakeStreamResponse([])

        with patch("backend.services.camera_gesture_service.requests.get", side_effect=fake_get):
            svc.register_stream("http://tablet.local:8080/video", auto_start=True)
            self.assertTrue(done_event.wait(timeout=3.0))
            time.sleep(0.1)
            status = svc.get_status()
            svc.stop_watching()

        self.assertEqual(len(triggered), 1)
        self.assertGreater(triggered[0], 10.0)
        self.assertTrue(status["summoned"])
        self.assertAlmostEqual(status["last_summon_bearing_deg"], triggered[0], places=4)
        self.assertIsNotNone(status["last_summon_at"])

    def test_camera_endpoints_register_status_ack_and_stop(self):
        with patch("backend.services.camera_gesture_service.requests.get") as mock_get:
            mock_get.return_value = _FakeStreamResponse([])

            r_reg = self.client.post(
                "/api/v1/robot/camera/register",
                json={"stream_url": "http://192.168.1.50:8080/video", "auto_start": False},
            )
            self.assertEqual(r_reg.status_code, 200)
            body = r_reg.json()
            self.assertEqual(body["stream_url"], "http://192.168.1.50:8080/video")
            self.assertFalse(body["watching"])
            self.assertFalse(body["summoned"])

            r_start = self.client.post("/api/v1/robot/camera/watch/start")
            self.assertEqual(r_start.status_code, 200)
            self.assertTrue(r_start.json()["watching"])

            # Simulate summon state then ack
            with camera_gesture_service._lock:
                camera_gesture_service._summoned = True
                camera_gesture_service._last_summon_bearing_deg = 12.5
                camera_gesture_service._last_summon_at = 123456.0

            r_status = self.client.get("/api/v1/robot/camera/status")
            self.assertEqual(r_status.status_code, 200)
            self.assertTrue(r_status.json()["summoned"])
            self.assertEqual(r_status.json()["last_summon_bearing_deg"], 12.5)

            r_ack = self.client.post("/api/v1/robot/camera/ack")
            self.assertEqual(r_ack.status_code, 200)
            self.assertFalse(r_ack.json()["summoned"])

            r_stop = self.client.post("/api/v1/robot/camera/watch/stop")
            self.assertEqual(r_stop.status_code, 200)
            self.assertFalse(r_stop.json()["watching"])

    def test_robot_on_summon_callback_pauses_loop_and_navs_to_lidar_person(self):
        pose = {"x": 1.0, "y": 2.0, "theta": 0.0}
        target_angle = math.radians(15.0)
        person_pt = [1.0 + 3.0 * math.cos(target_angle), 2.0 + 3.0 * math.sin(target_angle)]

        cb = camera_gesture_service._on_summon
        self.assertIsNotNone(cb)

        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), \
             patch.object(reeman_loop_service, "pause_for_summon") as mock_pause, \
             patch.object(robot_motion_service, "get_reeman_pose", return_value=pose), \
             patch.object(robot_motion_service, "get_reeman_laser", return_value={"coordinates": [person_pt]}), \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}) as mock_nav:
            cb(15.0)

        mock_pause.assert_called_once()
        mock_nav.assert_called_once()
        nav_x, nav_y, nav_theta = mock_nav.call_args[0]
        expected_travel = 3.0 - 0.65
        self.assertAlmostEqual(nav_x, 1.0 + expected_travel * math.cos(target_angle), places=6)
        self.assertAlmostEqual(nav_y, 2.0 + expected_travel * math.sin(target_angle), places=6)
        self.assertAlmostEqual(nav_theta, target_angle, places=6)

    def test_register_rejects_non_http_url(self):
        for bad_url in ("rtsp://192.168.1.50/live", "file:///etc/passwd", "192.168.1.50:8080/video"):
            resp = self.client.post(
                "/api/v1/robot/camera/register",
                json={"stream_url": bad_url, "auto_start": False},
            )
            self.assertEqual(resp.status_code, 400)

    def test_restart_watcher_uses_fresh_stop_event_and_isolates_old_thread(self):
        svc = CameraGestureService()
        svc.RECONNECT_DELAY_S = 0.05
        first_started = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()

        def fake_get(url, stream=True, timeout=(3, 10)):
            if "stream1" in url:
                first_started.set()
                release_first.wait(timeout=3.0)
                raise RuntimeError("stale stream1 error")
            second_started.set()
            return _FakeStreamResponse([])

        with patch("backend.services.camera_gesture_service.requests.get", side_effect=fake_get):
            try:
                svc.register_stream("http://tablet.local/stream1", auto_start=True)
                self.assertTrue(first_started.wait(timeout=2.0))

                # Restart onto stream2 while stream1 outlives stop_watching's 1.5s join timeout.
                svc.register_stream("http://tablet.local/stream2", auto_start=True)
                self.assertTrue(second_started.wait(timeout=2.0))

                # Now release stream1 so it raises and exits while stream2 is actively watching.
                release_first.set()
                time.sleep(0.05)

                status = svc.get_status()
                self.assertTrue(status["watching"])
                self.assertIsNone(status["last_error"])
            finally:
                release_first.set()
                svc.stop_watching()

    def test_dispatch_endpoint_proceeds_to_dispatch_commands(self):
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), \
             patch.object(
                 robot_motion_service,
                 "dispatch_commands",
                 return_value={"status": "dispatched", "executed_count": 1},
             ) as mock_dispatch:
            resp = self.client.post(
                "/api/v1/robot/dispatch",
                json={
                    "waypoints": [{"segment_distance_m": 1.0, "heading_deg": 0.0}],
                    "dry_run": False,
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["dispatch"]["status"], "dispatched")
        mock_dispatch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
