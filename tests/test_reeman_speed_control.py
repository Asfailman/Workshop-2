import math
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import (
    DEFAULT_MANUAL_SPEED_MPS,
    DEFAULT_PATH_SPEED_MPS,
    RESERVED_SPEED_POLYGON_NAME,
    clamp_speed_mps,
    compute_reeman_teleop_velocity,
    robot_motion_service,
)


class TestReemanSpeedControl(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        robot_motion_service.manual_speed_mps = DEFAULT_MANUAL_SPEED_MPS
        robot_motion_service.path_speed_mps = DEFAULT_PATH_SPEED_MPS

    def tearDown(self):
        robot_motion_service.manual_speed_mps = DEFAULT_MANUAL_SPEED_MPS
        robot_motion_service.path_speed_mps = DEFAULT_PATH_SPEED_MPS

    def test_clamp_speed_mps_bounds_and_nan(self):
        self.assertEqual(clamp_speed_mps(0.01, DEFAULT_MANUAL_SPEED_MPS), 0.1)
        self.assertEqual(clamp_speed_mps(2.5, DEFAULT_PATH_SPEED_MPS), 0.8)
        self.assertEqual(clamp_speed_mps(float("nan"), DEFAULT_MANUAL_SPEED_MPS), DEFAULT_MANUAL_SPEED_MPS)
        self.assertEqual(clamp_speed_mps(float("inf"), DEFAULT_PATH_SPEED_MPS), DEFAULT_PATH_SPEED_MPS)

    def test_compute_reeman_teleop_velocity_auto_scales_and_stops(self):
        self.assertEqual(compute_reeman_teleop_velocity("forward", 0.3), (0.3, 0.0))
        self.assertEqual(compute_reeman_teleop_velocity("backward", 0.6), (-0.6, 0.0))
        vx, vth = compute_reeman_teleop_velocity("left", 0.6)
        self.assertEqual(vx, 0.0)
        self.assertAlmostEqual(vth, 1.0, places=3)
        _, vth_low = compute_reeman_teleop_velocity("right", 0.1)
        self.assertAlmostEqual(vth_low, -0.2, places=3)
        self.assertEqual(compute_reeman_teleop_velocity("stop", 0.8), (0.0, 0.0))

    def test_set_reeman_path_speed_posts_nav_max_vel_x_config(self):
        post_resp = MagicMock(ok=True, status_code=200)
        post_resp.json.return_value = {"status": "success"}

        with patch(
            "backend.services.robot_motion_service.requests.post", return_value=post_resp
        ) as mock_post:
            res = robot_motion_service.set_reeman_path_speed(0.55, base_url="http://mock")
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["method"], "nav_max_vel_x_config")
            mock_post.assert_called_once()
            self.assertEqual(mock_post.call_args.args[0], "http://mock/cmd/nav_max_vel_x_config")
            self.assertEqual(mock_post.call_args.kwargs["json"], {"max_vel": 0.55})

    def test_get_reeman_nav_max_vel_reads_config(self):
        get_resp = MagicMock(ok=True, status_code=200)
        get_resp.json.return_value = {"navigation": {"max_vel_x": 0.6}}
        with patch("backend.services.robot_motion_service.requests.get", return_value=get_resp):
            self.assertAlmostEqual(
                robot_motion_service.get_reeman_nav_max_vel(base_url="http://mock"),
                0.6,
                places=3,
            )

    def test_speed_endpoints_and_teleop_linear_speed_mps(self):
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), patch.object(
            robot_motion_service,
            "send_reeman_speed",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_speed, patch.object(
            robot_motion_service,
            "set_reeman_path_speed",
            return_value={"status": "ok", "speed_mps": 0.5},
        ) as mock_path:
            r_set = self.client.post(
                "/api/v1/robot/speed",
                json={"manual_speed_mps": 0.45, "path_speed_mps": 0.5},
            )
            self.assertEqual(r_set.status_code, 200)
            body = r_set.json()
            self.assertAlmostEqual(body["manual_speed_mps"], 0.45, places=2)
            self.assertAlmostEqual(body["path_speed_mps"], 0.5, places=2)
            mock_path.assert_called_once_with(0.5)

            r_get = self.client.get("/api/v1/robot/speed")
            self.assertEqual(r_get.status_code, 200)
            self.assertAlmostEqual(r_get.json()["manual_speed_mps"], 0.45, places=2)

            r_teleop = self.client.post(
                "/api/v1/robot/teleop",
                json={"command": "forward", "amount": 15, "speed": 200, "linear_speed_mps": 0.6},
            )
            self.assertEqual(r_teleop.status_code, 200)
            mock_speed.assert_called_once_with(0.6, 0.0)


if __name__ == "__main__":
    unittest.main()
