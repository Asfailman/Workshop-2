import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.api.v1 import robot as robot_api  # noqa: E402
from backend.services.camera_gesture_service import CameraGestureService  # noqa: E402


class TestCameraSummonApproachIdle(unittest.TestCase):
    def test_summon_state_lifecycle_and_ack_reset(self) -> None:
        svc = CameraGestureService()
        self.assertEqual(svc.get_status()["summon_state"], "idle")
        self.assertIsNone(svc.get_status()["target_pose"])

        svc._handle_detected_summon(10.0, action="wave_summon", distance_m=5.0, track_id=1)
        self.assertEqual(svc.get_status()["summon_state"], "approaching")

        svc.set_summon_state("arrived")
        self.assertEqual(svc.get_status()["summon_state"], "arrived")

        svc.acknowledge_summon()
        status = svc.get_status()
        self.assertFalse(status["summoned"])
        self.assertEqual(status["summon_state"], "idle")
        self.assertIsNone(status["target_pose"])

    def test_handle_camera_summon_falls_back_to_yolo_distance_when_lidar_misses(self) -> None:
        sent_nav = []
        with patch.object(robot_api, "ROBOT_PROTOCOL", "reeman"), \
            patch.object(robot_api.loop_module.reeman_loop_service, "pause_for_summon"), \
            patch.object(robot_api.robot_patrol_service, "save_summon_anchor"), \
            patch.object(robot_api.robot_motion_service, "get_reeman_pose", return_value={"x": 0.0, "y": 0.0, "theta": 0.0}), \
            patch.object(robot_api.robot_motion_service, "get_reeman_laser", return_value={"coordinates": []}), \
            patch.object(robot_api.robot_motion_service, "find_nearest_person_from_laser", return_value=None), \
            patch.object(robot_api.robot_motion_service, "send_reeman_nav", side_effect=lambda x, y, t: sent_nav.append((x, y, t))), \
            patch.object(robot_api.threading, "Thread") as mock_thread:
            robot_api.camera_gesture_service.acknowledge_summon()
            robot_api._handle_camera_summon(bearing_deg=0.0, distance_m=5.0)

        self.assertEqual(len(sent_nav), 1)
        tx, ty, ttheta = sent_nav[0]
        self.assertAlmostEqual(tx, 5.0 - 1.35, delta=0.05)
        self.assertAlmostEqual(ty, 0.0, delta=0.05)
        self.assertAlmostEqual(ttheta, 0.0, delta=0.05)
        self.assertEqual(robot_api.camera_gesture_service.get_status()["summon_state"], "approaching")
        mock_thread.return_value.start.assert_called_once()
        robot_api.camera_gesture_service.acknowledge_summon()

    def test_monitor_arrival_transitions_to_arrived_within_radius(self) -> None:
        svc = robot_api.camera_gesture_service
        svc.set_summon_state("approaching", target_pose={"x": 4.0, "y": 0.0, "theta": 0.0})
        poses = [
            {"x": 2.0, "y": 0.0, "theta": 0.0},
            {"x": 3.7, "y": 0.0, "theta": 0.0},  # within 0.45m of (4.0, 0.0)
        ]
        with patch.object(robot_api.robot_motion_service, "get_reeman_pose", side_effect=poses):
            robot_api._monitor_camera_summon_arrival(4.0, 0.0, timeout_s=2.0, poll_s=0.01)
        self.assertEqual(svc.get_status()["summon_state"], "arrived")
        svc.acknowledge_summon()

    def test_monitor_arrival_transitions_to_arrived_on_timeout(self) -> None:
        svc = robot_api.camera_gesture_service
        svc.set_summon_state("approaching", target_pose={"x": 8.0, "y": 0.0, "theta": 0.0})
        with patch.object(
            robot_api.robot_motion_service,
            "get_reeman_pose",
            return_value={"x": 0.0, "y": 0.0, "theta": 0.0},
        ):
            robot_api._monitor_camera_summon_arrival(8.0, 0.0, timeout_s=0.05, poll_s=0.01)
        self.assertEqual(svc.get_status()["summon_state"], "arrived")
        svc.acknowledge_summon()

    def test_close_person_stops_in_place_without_nav(self) -> None:
        with patch.object(robot_api, "ROBOT_PROTOCOL", "reeman"), \
            patch.object(robot_api.loop_module.reeman_loop_service, "pause_for_summon") as mock_pause, \
            patch.object(robot_api.robot_patrol_service, "save_summon_anchor"), \
            patch.object(robot_api.robot_motion_service, "get_reeman_pose", return_value={"x": 0.0, "y": 0.0, "theta": 0.0}), \
            patch.object(robot_api.robot_motion_service, "get_reeman_laser", return_value={"coordinates": []}), \
            patch.object(robot_api.robot_motion_service, "find_nearest_person_from_laser", return_value=None), \
            patch.object(robot_api.robot_motion_service, "cancel_reeman_nav") as mock_cancel, \
            patch.object(robot_api.robot_motion_service, "send_reeman_speed") as mock_speed, \
            patch.object(robot_api.robot_motion_service, "send_reeman_nav") as mock_nav, \
            patch.object(robot_api.threading, "Thread") as mock_thread:
            robot_api.camera_gesture_service.acknowledge_summon()
            robot_api._handle_camera_summon(bearing_deg=0.0, distance_m=1.2)  # <= 1.5m

        mock_pause.assert_called_once()
        mock_cancel.assert_called_once()
        mock_speed.assert_called_once_with(0.0, 0.0)
        mock_nav.assert_not_called()
        self.assertEqual(robot_api.camera_gesture_service.get_status()["summon_state"], "arrived")
        mock_thread.return_value.start.assert_not_called()
        robot_api.camera_gesture_service.acknowledge_summon()


if __name__ == "__main__":
    unittest.main()
