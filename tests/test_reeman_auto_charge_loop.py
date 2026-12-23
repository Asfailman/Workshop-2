import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.api.v1.robot import ReemanChargeRequest, ReemanLoopStartRequest
from backend.main import app
from backend.services import reeman_loop_service as loop_module
from backend.services.reeman_loop_service import ReemanLoopService, reeman_loop_service
from backend.services.robot_motion_service import robot_motion_service


SAMPLE_POINTS = [
    {"name": "Point_A", "x": 1.0, "y": 2.0, "theta_deg": 0.0},
    {"name": "Point_B", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
]


class TestReemanAutoChargeLoop(unittest.TestCase):
    def setUp(self):
        self.service = ReemanLoopService()
        self.client = TestClient(app)

    def tearDown(self):
        with patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.stop_loop(cancel_nav=False)

    def test_normal_battery_50_navigates_without_charging(self):
        nav_called = threading.Event()

        def fake_nav(x, y, theta):
            nav_called.set()
            return {"status": "ok"}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(
                 robot_motion_service,
                 "get_reeman_base_status",
                 return_value={"battery": 50, "chargeFlag": 0, "emergencyButton": 0},
             ), \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav) as mock_nav, \
             patch.object(robot_motion_service, "send_reeman_charge") as mock_charge, \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 1.0, "y": 2.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 3}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            status = self.service.start_loop(SAMPLE_POINTS)
            self.assertTrue(status["running"])
            self.assertFalse(status["charging"])
            self.assertEqual(status["low_battery_pct"], 20)
            self.assertEqual(status["resume_battery_pct"], 80)

            self.assertTrue(nav_called.wait(timeout=2.0), "Expected send_reeman_nav to be called")
            self.service.stop_loop(cancel_nav=False)

        mock_nav.assert_called()
        mock_charge.assert_not_called()
        final_status = self.service.get_status()
        self.assertEqual(final_status["battery"], 50)
        self.assertEqual(final_status["charge_flag"], 0)
        self.assertFalse(final_status["charging"])

    def test_low_battery_18_auto_charges_and_resumes_at_80(self):
        self.service._points = list(SAMPLE_POINTS)
        self.service._running = True
        self.service._low_battery_pct = 20
        self.service._resume_battery_pct = 80
        self.service._charge_point = "charging_pile"

        statuses = iter([
            {"battery": 18, "chargeFlag": 0, "emergencyButton": 0},
            {"battery": 45, "chargeFlag": 1, "emergencyButton": 0},
            {"battery": 80, "chargeFlag": 1, "emergencyButton": 0},
        ])
        observed_mid_charge = []

        def fake_base_status():
            val = next(statuses)
            if val["battery"] == 80:
                # Before returning 80%, record status observed after 45% poll
                observed_mid_charge.append(self.service.get_status())
            return val

        with patch.object(self.service, "CHARGE_POLL_INTERVAL_S", 0.01), \
             patch.object(robot_motion_service, "get_reeman_base_status", side_effect=fake_base_status), \
             patch.object(robot_motion_service, "send_reeman_charge", return_value={"status": "ok"}) as mock_charge:
            resumed = self.service._check_and_handle_auto_charge()

        self.assertTrue(resumed)
        mock_charge.assert_called_once_with(point="charging_pile", dock_type=1)
        self.assertEqual(len(observed_mid_charge), 1)
        self.assertTrue(observed_mid_charge[0]["charging"])
        self.assertEqual(observed_mid_charge[0]["battery"], 45)
        self.assertIn("Charging (45%)", observed_mid_charge[0]["status_text"])

        after = self.service.get_status()
        self.assertFalse(after["charging"])
        self.assertEqual(after["battery"], 80)
        self.assertIn("Charged (80%)", after["status_text"])

    def test_run_loop_resumes_nav_to_saved_waypoint_after_auto_charge(self):
        nav_calls = []
        resumed_nav_event = threading.Event()

        # Sequence:
        # 1. Top of leg 0 (Point_A): battery 50 -> starts nav to Point_A
        # 2. Inside leg 0 poll: battery 18 -> charges, polls 45 -> polls 80 -> returns True
        # 3. Re-enters outer loop at idx=0 (Point_A): battery 80 -> sends nav to Point_A again!
        base_statuses = [
            {"battery": 50, "chargeFlag": 0, "emergencyButton": 0},
            {"battery": 18, "chargeFlag": 0, "emergencyButton": 0},
            {"battery": 45, "chargeFlag": 1, "emergencyButton": 0},
            {"battery": 80, "chargeFlag": 1, "emergencyButton": 0},
            {"battery": 80, "chargeFlag": 0, "emergencyButton": 0},
        ]
        status_idx = 0

        def fake_base_status():
            nonlocal status_idx
            val = base_statuses[min(status_idx, len(base_statuses) - 1)]
            status_idx += 1
            return val

        def fake_nav(x, y, theta):
            nav_calls.append((x, y))
            if len(nav_calls) >= 2:
                resumed_nav_event.set()
            return {"status": "ok"}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(self.service, "CHARGE_POLL_INTERVAL_S", 0.01), \
             patch.object(robot_motion_service, "get_reeman_base_status", side_effect=fake_base_status), \
             patch.object(robot_motion_service, "send_reeman_charge", return_value={"status": "ok"}) as mock_charge, \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 0.0, "y": 0.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 1}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.start_loop(SAMPLE_POINTS)
            self.assertTrue(resumed_nav_event.wait(timeout=3.0), "Expected loop to resume nav to Point_A after charging")
            self.service.stop_loop(cancel_nav=False)

        mock_charge.assert_called_once_with(point="charging_pile", dock_type=1)
        # Both nav calls should target Point_A (1.0, 2.0) because idx was preserved across charge!
        self.assertGreaterEqual(len(nav_calls), 2)
        self.assertEqual(nav_calls[0], (1.0, 2.0))
        self.assertEqual(nav_calls[1], (1.0, 2.0))

    def test_emergency_button_1_does_not_trigger_auto_charge(self):
        self.service._points = list(SAMPLE_POINTS)
        self.service._running = True
        self.service._low_battery_pct = 20
        self.service._resume_battery_pct = 80

        with patch.object(
            robot_motion_service,
            "get_reeman_base_status",
            return_value={"battery": 10, "chargeFlag": 0, "emergencyButton": 1},
        ), patch.object(robot_motion_service, "send_reeman_charge") as mock_charge:
            triggered = self.service._check_and_handle_auto_charge()

        self.assertFalse(triggered)
        mock_charge.assert_not_called()
        self.assertFalse(self.service.get_status()["charging"])
        self.assertEqual(self.service.get_status()["battery"], 10)

    def test_robot_api_schemas_and_loop_start_thresholds(self):
        charge_req = ReemanChargeRequest()
        self.assertEqual(charge_req.type, 1)
        self.assertEqual(charge_req.point, "charging_pile")

        loop_req = ReemanLoopStartRequest(points=SAMPLE_POINTS)
        self.assertEqual(loop_req.low_battery_pct, 20)
        self.assertEqual(loop_req.resume_battery_pct, 80)

        with patch.object(
            reeman_loop_service,
            "start_loop",
            return_value={"running": True, "low_battery_pct": 15, "resume_battery_pct": 85},
        ) as mock_start:
            resp = self.client.post(
                "/api/v1/robot/reeman/loop/start",
                json={
                    "points": SAMPLE_POINTS,
                    "low_battery_pct": 15,
                    "resume_battery_pct": 85,
                },
            )
        self.assertEqual(resp.status_code, 200)
        mock_start.assert_called_once_with(
            [
                {"name": "Point_A", "x": 1.0, "y": 2.0, "theta_deg": 0.0},
                {"name": "Point_B", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
            ],
            low_battery_pct=15,
            resume_battery_pct=85,
        )


if __name__ == "__main__":
    unittest.main()
