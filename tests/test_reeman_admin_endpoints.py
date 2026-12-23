import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import robot_motion_service


class TestReemanAdminEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_nav_cancel_resume_and_reloc_endpoints(self):
        with patch.object(
            robot_motion_service,
            "send_reeman_nav",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_nav, patch.object(
            robot_motion_service,
            "cancel_reeman_nav",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_cancel, patch.object(
            robot_motion_service,
            "resume_reeman_nav",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_resume, patch.object(
            robot_motion_service,
            "relocate_reeman_pose",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_reloc:
            r_nav = self.client.post("/api/v1/robot/nav", json={"x": 0.56, "y": 4.14, "theta": -1.5})
            self.assertEqual(r_nav.status_code, 200)
            self.assertEqual(r_nav.json()["nav"]["status"], "ok")
            mock_nav.assert_called_once_with(0.56, 4.14, -1.5)

            r_cancel = self.client.post("/api/v1/robot/nav/cancel")
            self.assertEqual(r_cancel.status_code, 200)
            self.assertEqual(r_cancel.json()["nav_cancel"]["status"], "ok")
            mock_cancel.assert_called_once()

            r_resume = self.client.post("/api/v1/robot/nav/resume")
            self.assertEqual(r_resume.status_code, 200)
            self.assertEqual(r_resume.json()["nav_resume"]["status"], "ok")
            mock_resume.assert_called_once()

            r_reloc = self.client.post("/api/v1/robot/reloc", json={"x": -1.04, "y": 5.57, "theta": -1.42})
            self.assertEqual(r_reloc.status_code, 200)
            self.assertEqual(r_reloc.json()["reloc"]["status"], "ok")
            mock_reloc.assert_called_once_with(-1.04, 5.57, -1.42)

    def test_positions_and_pose_endpoints(self):
        sample_positions = {
            "Point_A": ["0.56", "4.14", "-86.23"],
            "charging_pile": ["-1.04", "5.57", "-81.58"],
        }
        with patch.object(
            robot_motion_service,
            "get_reeman_positions",
            return_value=sample_positions,
        ), patch.object(
            robot_motion_service,
            "get_reeman_pose",
            return_value={"x": 0.04, "y": 5.46, "theta": -2.31},
        ), patch.object(
            robot_motion_service,
            "get_reeman_base_status",
            return_value={"battery": 51, "chargeFlag": 1, "emergencyButton": 0},
        ):
            r_pos = self.client.get("/api/v1/robot/positions")
            self.assertEqual(r_pos.status_code, 200)
            self.assertEqual(r_pos.json()["positions"], sample_positions)

            r_pose = self.client.get("/api/v1/robot/pose")
            self.assertEqual(r_pose.status_code, 200)
            self.assertEqual(r_pose.json()["pose"]["x"], 0.04)
            self.assertEqual(r_pose.json()["base_status"]["battery"], 51)

    def test_teleop_reeman_protocol(self):
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), patch.object(
            robot_motion_service,
            "send_reeman_speed",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_speed:
            r = self.client.post("/api/v1/robot/teleop", json={"command": "forward", "amount": 15, "speed": 200})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["dispatch"]["status"], "dispatched")
            self.assertEqual(r.json()["dispatch"]["protocol"], "reeman")
            mock_speed.assert_called_once_with(0.3, 0.0)


if __name__ == "__main__":
    unittest.main()
