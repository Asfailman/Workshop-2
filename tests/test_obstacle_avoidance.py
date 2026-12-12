import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "module_1_back_end"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.services.robot_patrol_service import RobotPatrolService
from scripts.mock_daman_bridge import MockDamanState, create_mock_bridge_app


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_patrol_avoids_front_obstacle_and_returns_to_recorded_path(tmp_path):
    store_file = tmp_path / "patrol_paths.json"
    service = RobotPatrolService(store_path=store_file)

    service.start_recording("lobby_loop")
    service.record_command("forward", amount=40, speed=200)
    service.record_command("forward", amount=40, speed=200)
    service.stop_recording(auto_close_loop=False, dwell_seconds=0.0, speed=200)

    sent_commands = []
    obstacle_checks = {"count": 0}

    def fake_post(url, json=None, timeout=5):
        sent_commands.append(json)
        return _FakeResponse(200, {"status": "ok"})

    def fake_get(url, timeout=0.4):
        obstacle_checks["count"] += 1
        if obstacle_checks["count"] == 1:
            return _FakeResponse(
                200,
                {
                    "blocked": True,
                    "front_distance_cm": 40.0,
                    "left_clear": True,
                    "right_clear": False,
                },
            )
        return _FakeResponse(
            200,
            {
                "blocked": False,
                "front_distance_cm": None,
                "left_clear": True,
                "right_clear": True,
            },
        )

    service.start_patrol(
        name="lobby_loop",
        step_delay_s=0.0,
        dwell_seconds=0.0,
        max_laps=1,
        base_url="http://mock:8088",
        http_post=fake_post,
        http_get=fake_get,
    )

    deadline = time.time() + 5.0
    while time.time() < deadline:
        status = service.get_patrol_status()
        if status["state"] in ("COMPLETED", "ERROR"):
            break
        time.sleep(0.05)

    final_status = service.get_patrol_status()
    assert final_status["state"] == "COMPLETED"
    assert final_status["obstacle"]["avoidance_count"] == 1
    assert any(cmd["command"] == "stop" for cmd in sent_commands)
    assert any(cmd["command"] == "left" and cmd["amount"] == 45 for cmd in sent_commands)
    assert any(cmd["command"] == "right" and cmd["amount"] == 45 for cmd in sent_commands)
    assert final_status["last_pose"] is not None


def test_patrol_stops_safely_when_boxed_in_on_all_sides(tmp_path):
    store_file = tmp_path / "patrol_paths.json"
    service = RobotPatrolService(store_path=store_file)

    service.start_recording("narrow_hall")
    service.record_command("forward", amount=40, speed=200)
    service.stop_recording(auto_close_loop=False, dwell_seconds=0.0, speed=200)

    def fake_post(url, json=None, timeout=5):
        return _FakeResponse(200, {"status": "ok"})

    def fake_get(url, timeout=0.4):
        return _FakeResponse(
            200,
            {
                "blocked": True,
                "front_distance_cm": 30.0,
                "left_clear": False,
                "right_clear": False,
            },
        )

    service.start_patrol(
        name="narrow_hall",
        step_delay_s=0.0,
        dwell_seconds=0.0,
        max_laps=1,
        base_url="http://mock:8088",
        http_post=fake_post,
        http_get=fake_get,
    )

    deadline = time.time() + 5.0
    while time.time() < deadline:
        status = service.get_patrol_status()
        if status["state"] in ("COMPLETED", "ERROR"):
            break
        time.sleep(0.05)

    final_status = service.get_patrol_status()
    assert final_status["state"] == "ERROR"
    assert "all sides" in (final_status["last_error"] or "").lower()


def test_mock_bridge_obstacle_sensor_endpoint():
    state = MockDamanState()
    app = create_mock_bridge_app(state)
    client = TestClient(app)

    resp = client.post(
        "/sim/obstacles",
        json={"obstacles": [{"x_m": 0.7, "y_m": 0.0, "radius_m": 0.25, "label": "human"}]},
    )
    assert resp.status_code == 200

    sensor = client.get("/sensors/obstacle")
    assert sensor.status_code == 200
    body = sensor.json()
    assert body["blocked"] is True
    assert body["front_distance_cm"] == 45.0
    assert body["left_clear"] is True
    assert body["right_clear"] is True
