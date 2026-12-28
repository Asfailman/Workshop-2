import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.api.v1 import robot as robot_api  # noqa: E402
from backend.services.reeman_loop_service import ReemanLoopService  # noqa: E402


class TestReemanLoopResumeToNextWaypoint(unittest.TestCase):
    def test_multi_summon_keeps_targeting_B_until_B_reached_then_targets_C(self) -> None:
        svc = ReemanLoopService()
        points = [
            {"name": "A", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "B", "x": 10.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "C", "x": 20.0, "y": 0.0, "theta_deg": 0.0},
        ]

        # Driving A -> B (40% way): active_index == 1 (B)
        svc._points = list(points)
        svc._active_index = 1
        svc._lap = 1
        svc._running = True

        # User 1 waves at 40% to B -> pause & resume must target B (index 1), not 40% spot
        svc.pause_for_summon()
        self.assertEqual(svc._paused_index, 1)
        with patch.object(svc, "start_loop", return_value={"running": True}) as mock_start:
            svc.resume_from_summon()
            self.assertEqual(mock_start.call_args.kwargs["start_index"], 1)
            self.assertNotIn("return_anchor", mock_start.call_args.kwargs)

        # User 2 waves while STILL returning to B (B not yet reached) -> still targets B (index 1)
        svc._points = list(points)
        svc._active_index = 1
        svc._lap = 1
        svc._running = True
        svc.pause_for_summon()
        self.assertEqual(svc._paused_index, 1)
        with patch.object(svc, "start_loop", return_value={"running": True}) as mock_start:
            svc.resume_from_summon()
            self.assertEqual(mock_start.call_args.kwargs["start_index"], 1)

        # Robot arrives at B and moves on to C -> active_index == 2 (C)
        svc._points = list(points)
        svc._active_index = 2
        svc._lap = 1
        svc._running = True
        svc.pause_for_summon()
        self.assertEqual(svc._paused_index, 2)
        with patch.object(svc, "start_loop", return_value={"running": True}) as mock_start:
            svc.resume_from_summon()
            self.assertEqual(mock_start.call_args.kwargs["start_index"], 2)

    def test_second_camera_summon_ignored_while_approaching_or_arrived(self) -> None:
        for active_state in ("approaching", "arrived"):
            robot_api.camera_gesture_service.set_summon_state(active_state)
            with patch.object(robot_api.loop_module.reeman_loop_service, "pause_for_summon") as mock_pause, \
                patch.object(robot_api.robot_motion_service, "send_reeman_nav") as mock_nav:
                robot_api._handle_camera_summon(bearing_deg=15.0, distance_m=4.0)
                mock_pause.assert_not_called()
                mock_nav.assert_not_called()
        robot_api.camera_gesture_service.acknowledge_summon()

    def test_return_endpoint_clears_summon_state_and_resumes_directly(self) -> None:
        robot_api.camera_gesture_service.set_summon_state("arrived")
        saved_anchor = {"x_m": 4.0, "y_m": 0.0, "heading_deg": 0.0}
        with patch.object(robot_api, "ROBOT_MODE", "hardware"), \
            patch.object(robot_api, "ROBOT_PROTOCOL", "reeman"), \
            patch.object(
                robot_api.robot_patrol_service,
                "get_patrol_status",
                return_value={"summon_anchor_pose": saved_anchor, "last_pose": {"x_m": 6.0, "y_m": 2.0, "heading_deg": 0.0}},
            ), \
            patch.object(robot_api.loop_module.reeman_loop_service, "has_paused_loop", return_value=True), \
            patch.object(
                robot_api.loop_module.reeman_loop_service,
                "resume_from_summon",
                return_value={"running": True},
            ) as mock_resume:
            req = robot_api.RobotReturnRequest(resume_patrol=True)
            res = asyncio.run(robot_api.return_robot_to_patrol(req))

        # Ready for User 2 immediately while heading back to B
        self.assertEqual(robot_api.camera_gesture_service.get_status()["summon_state"], "idle")
        self.assertTrue(res["dispatch"]["resumed_loop"])
        mock_resume.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
