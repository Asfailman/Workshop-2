import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import RobotMotionService, robot_motion_service


class TestReemanLidarSummon(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.service = RobotMotionService()

    def test_find_nearest_person_from_laser_filters_fov_and_distance_and_picks_nearest(self):
        pose = {"x": 1.0, "y": 2.0, "theta": math.radians(90.0)}  # facing +Y
        # Points in map coordinates relative to (1, 2), robot heading +Y (90 deg):
        # - Too close: 0.4 m ahead -> (1.0, 2.4) -> ignored (< 0.6 m)
        # - Too far: 8.5 m ahead -> (1.0, 10.5) -> ignored (> 8.0 m)
        # - Outside FOV (+45 deg from +Y): 1.5 m at 135 deg world -> ignored (> 25 deg)
        # - Outside FOV (-45 deg from +Y): 1.5 m at 45 deg world -> ignored (> 25 deg)
        # - Valid farther: 4.0 m ahead -> (1.0, 6.0)
        # - Valid nearest in FOV (+10 deg from +Y, i.e., 100 deg world, dist 2.0 m)
        near_angle = math.radians(100.0)
        nearest_pt = [1.0 + 2.0 * math.cos(near_angle), 2.0 + 2.0 * math.sin(near_angle)]
        out_left = [1.0 + 1.5 * math.cos(math.radians(135.0)), 2.0 + 1.5 * math.sin(math.radians(135.0))]
        out_right = [1.0 + 1.5 * math.cos(math.radians(45.0)), 2.0 + 1.5 * math.sin(math.radians(45.0))]

        laser_coords = [
            [1.0, 2.4],
            [1.0, 10.5],
            out_left,
            out_right,
            [1.0, 6.0],
            nearest_pt,
        ]

        target = self.service.find_nearest_person_from_laser(laser_coords, pose)
        self.assertIsNotNone(target)
        self.assertAlmostEqual(target["x"], nearest_pt[0], places=6)
        self.assertAlmostEqual(target["y"], nearest_pt[1], places=6)
        self.assertAlmostEqual(target["distance_m"], 2.0, places=6)
        self.assertAlmostEqual(target["world_angle_rad"], near_angle, places=6)

    def test_find_nearest_person_from_laser_respects_bearing_deg_and_returns_none_when_empty(self):
        pose = {"x": 0.0, "y": 0.0, "theta": 0.0}
        # Point at +30 deg, 3.0 m away: outside +-25 deg around 0, but inside +-25 deg around bearing_deg=30
        pt_angle = math.radians(30.0)
        pt = [3.0 * math.cos(pt_angle), 3.0 * math.sin(pt_angle)]

        self.assertIsNone(self.service.find_nearest_person_from_laser([pt], pose, bearing_deg=0.0))
        target = self.service.find_nearest_person_from_laser([pt], pose, bearing_deg=30.0)
        self.assertIsNotNone(target)
        self.assertAlmostEqual(target["distance_m"], 3.0, places=6)
        self.assertAlmostEqual(target["world_angle_rad"], pt_angle, places=6)

        self.assertIsNone(self.service.find_nearest_person_from_laser([], pose))

    def test_summon_reeman_with_use_lidar_refines_nav_target(self):
        pose = {"x": 1.0, "y": 2.0, "theta": 0.0}
        # Person at 3.0 m along +10 deg in world frame
        target_angle = math.radians(10.0)
        person_pt = [1.0 + 3.0 * math.cos(target_angle), 2.0 + 3.0 * math.sin(target_angle)]

        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), \
             patch("backend.api.v1.robot.ROBOT_MODE", "real"), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value=pose), \
             patch.object(robot_motion_service, "get_reeman_laser", return_value={"coordinates": [person_pt]}) as mock_laser, \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok", "http_status": 200}) as mock_nav:
            resp = self.client.post(
                "/api/v1/robot/summon",
                json={
                    "bearing_deg": 0.0,
                    "estimated_distance_cm": 500.0,
                    "stop_distance_cm": 20.0,
                    "use_lidar": True,
                },
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["dispatch"]["status"], "dispatched")
        self.assertEqual(body["dispatch"]["protocol"], "reeman")
        mock_laser.assert_called_once()

        # travel_m = max(0.0, 3.0 - max(0.65, 0.20)) = 2.35 m
        expected_travel = 3.0 - 0.65
        expected_x = 1.0 + expected_travel * math.cos(target_angle)
        expected_y = 2.0 + expected_travel * math.sin(target_angle)
        mock_nav.assert_called_once()
        nav_x, nav_y, nav_theta = mock_nav.call_args[0]
        self.assertAlmostEqual(nav_x, expected_x, places=6)
        self.assertAlmostEqual(nav_y, expected_y, places=6)
        self.assertAlmostEqual(nav_theta, target_angle, places=6)

    def test_summon_reeman_falls_back_when_lidar_empty_or_disabled(self):
        pose = {"x": 1.0, "y": 2.0, "theta": 0.0}

        # Case 1: use_lidar=True but laser returns no valid person in FOV -> fallback
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), \
             patch("backend.api.v1.robot.ROBOT_MODE", "real"), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value=pose), \
             patch.object(robot_motion_service, "get_reeman_laser", return_value={"coordinates": [[1.0, 2.2]]}), \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}) as mock_nav:
            resp = self.client.post(
                "/api/v1/robot/summon",
                json={
                    "bearing_deg": 15.0,
                    "estimated_distance_cm": 200.0,
                    "stop_distance_cm": 50.0,
                    "use_lidar": True,
                },
            )
        self.assertEqual(resp.status_code, 200)
        nav_x, nav_y, nav_theta = mock_nav.call_args[0]
        expected_theta = math.radians(15.0)
        self.assertAlmostEqual(nav_x, 1.0 + 1.5 * math.cos(expected_theta), places=6)
        self.assertAlmostEqual(nav_y, 2.0 + 1.5 * math.sin(expected_theta), places=6)
        self.assertAlmostEqual(nav_theta, expected_theta, places=6)

        # Case 2: use_lidar=False -> laser is not called
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), \
             patch("backend.api.v1.robot.ROBOT_MODE", "real"), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value=pose), \
             patch.object(robot_motion_service, "get_reeman_laser") as mock_laser, \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}) as mock_nav:
            resp = self.client.post(
                "/api/v1/robot/summon",
                json={
                    "bearing_deg": -10.0,
                    "estimated_distance_cm": 250.0,
                    "stop_distance_cm": 50.0,
                    "use_lidar": False,
                },
            )
        self.assertEqual(resp.status_code, 200)
        mock_laser.assert_not_called()
        nav_x, nav_y, nav_theta = mock_nav.call_args[0]
        expected_theta = math.radians(-10.0)
        self.assertAlmostEqual(nav_x, 1.0 + 2.0 * math.cos(expected_theta), places=6)
        self.assertAlmostEqual(nav_y, 2.0 + 2.0 * math.sin(expected_theta), places=6)
        self.assertAlmostEqual(nav_theta, expected_theta, places=6)


if __name__ == "__main__":
    unittest.main()
