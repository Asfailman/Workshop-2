import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.api.v1 import robot as robot_api


class TestTabletScreenStates(unittest.TestCase):
    def setUp(self):
        robot_api.set_returning_to_charge(False)

    def tearDown(self):
        robot_api.set_returning_to_charge(False)

    def test_returning_to_charge_clears_when_docked_after_unplugged(self):
        robot_api.set_returning_to_charge(True)
        # First poll: robot is unplugged and driving toward charger (chargeFlag=0)
        with (
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_base_status",
                return_value={"battery": 55, "chargeFlag": 0},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                return_value={"status": 1},
            ),
        ):
            status = robot_api.get_charge_screen_status()
        self.assertEqual(status, {"returning_to_charge": True, "charge_flag": 0})

        # Second poll: robot is docked on charger (chargeFlag=1) and stopped (status=3)
        with (
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_base_status",
                return_value={"battery": 55, "chargeFlag": 1},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                return_value={"status": 3},
            ),
        ):
            status = robot_api.get_charge_screen_status()
        self.assertEqual(status, {"returning_to_charge": False, "charge_flag": 1})

    def test_returning_to_charge_does_not_clear_immediately_when_flag_nonzero(self):
        robot_api.set_returning_to_charge(True)
        with (
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_base_status",
                return_value={"battery": 33, "chargeFlag": 1},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                return_value={"status": 2},
            ),
        ):
            status = robot_api.get_charge_screen_status()
        # Must remain True initially so the chest tablet actually displays the charging screen.
        self.assertTrue(status["returning_to_charge"])

    def test_returning_to_charge_stays_true_when_base_status_none(self):
        robot_api.set_returning_to_charge(True)
        with patch.object(
            robot_api.robot_motion_service,
            "get_reeman_base_status",
            return_value=None,
        ):
            status = robot_api.get_charge_screen_status()
        self.assertEqual(status, {"returning_to_charge": True, "charge_flag": 0})

    def test_stop_clears_returning_to_charge(self):
        robot_api.set_returning_to_charge(True)
        with patch.object(
            robot_api.robot_motion_service,
            "get_reeman_base_status",
            return_value={"battery": 40, "chargeFlag": 0},
        ):
            self.assertTrue(robot_api.get_charge_screen_status()["returning_to_charge"])

        robot_api.set_returning_to_charge(False)
        with patch.object(
            robot_api.robot_motion_service,
            "get_reeman_base_status",
            return_value={"battery": 40, "chargeFlag": 0},
        ):
            self.assertFalse(robot_api.get_charge_screen_status()["returning_to_charge"])

    def test_summon_arrival_waits_until_stopped(self):
        calls = []
        mb_responses = [{"status": 1}, {"status": 1}, {"status": 3}]
        mb_iter = iter(mb_responses)

        def fake_set_summon_state(state, target_pose=None):
            calls.append(state)

        with (
            patch.object(
                robot_api.camera_gesture_service,
                "get_status",
                return_value={"summon_state": "approaching"},
            ),
            patch.object(
                robot_api.camera_gesture_service,
                "set_summon_state",
                side_effect=fake_set_summon_state,
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_pose",
                return_value={"x": 1.1, "y": 2.0, "theta": 0.0},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                side_effect=lambda: next(mb_iter, {"status": 3}),
            ),
            patch.object(robot_api.time, "sleep", return_value=None),
        ):
            robot_api._monitor_camera_summon_arrival(
                target_x=1.0,
                target_y=2.0,
                timeout_s=10.0,
                poll_s=0.0,
                arrival_radius_m=0.45,
            )

        self.assertEqual(calls, ["arrived"])
        self.assertEqual(list(mb_iter), [])

    def test_summon_arrival_ignores_stale_idle_before_nav_starts(self):
        calls = []
        # Poll 1: stale status=3 before move_base starts moving
        # Poll 2: status=1 (active navigation started)
        # Poll 3: status=3 (navigation finished & stopped)
        mb_responses = [{"status": 3}, {"status": 1}, {"status": 3}]
        mb_iter = iter(mb_responses)

        def fake_set_summon_state(state, target_pose=None):
            calls.append(state)

        with (
            patch.object(
                robot_api.camera_gesture_service,
                "get_status",
                return_value={"summon_state": "approaching"},
            ),
            patch.object(
                robot_api.camera_gesture_service,
                "set_summon_state",
                side_effect=fake_set_summon_state,
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_pose",
                return_value={"x": 1.1, "y": 2.0, "theta": 0.0},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                side_effect=lambda: next(mb_iter, {"status": 3}),
            ),
            patch.object(robot_api.time, "sleep", return_value=None),
        ):
            robot_api._monitor_camera_summon_arrival(
                target_x=1.0,
                target_y=2.0,
                timeout_s=10.0,
                poll_s=0.0,
                arrival_radius_m=0.45,
            )

        self.assertEqual(calls, ["arrived"])
        self.assertEqual(list(mb_iter), [])

    def test_return_endpoint_clears_returning_to_charge(self):
        import asyncio

        robot_api.set_returning_to_charge(True)
        req = robot_api.RobotReturnRequest(dry_run=True)
        asyncio.run(robot_api.return_robot_to_patrol(req))
        with (
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_base_status",
                return_value={"battery": 50, "chargeFlag": 0},
            ),
            patch.object(
                robot_api.robot_motion_service,
                "get_reeman_movebase_status",
                return_value={"status": 1},
            ),
        ):
            status = robot_api.get_charge_screen_status()
        self.assertFalse(status["returning_to_charge"])


if __name__ == "__main__":
    unittest.main()
