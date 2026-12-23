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
    from backend.services.vision_obstacle_service import DetectedObstacle, VisionObstacleService

    store_file = tmp_path / "patrol_paths.json"
    vision = VisionObstacleService(stop_threshold_cm=15.0)
    service = RobotPatrolService(store_path=store_file, obstacle_service=vision)

    service.start_recording("lobby_loop")
    service.record_command("forward", amount=40, speed=200)
    service.record_command("forward", amount=40, speed=200)
    service.stop_recording(auto_close_loop=False, dwell_seconds=0.0, speed=200)

    sent_commands = []
    calls = {"n": 0}
    orig_assess = vision.assess_clearance

    def dynamic_assess(stop_threshold_cm=None):
        calls["n"] += 1
        if calls["n"] <= 2:
            vision._simulated_obstacles = [
                DetectedObstacle(label="person", sector="center", distance_cm=10.0),
                DetectedObstacle(label="wall", sector="right", distance_cm=12.0),
            ]
        else:
            vision._simulated_obstacles = []
        return orig_assess(stop_threshold_cm=stop_threshold_cm)

    vision.assess_clearance = dynamic_assess

    def fake_post(url, json=None, timeout=5):
        sent_commands.append(json)
        return _FakeResponse(200, {"status": "ok"})

    service.start_patrol(
        name="lobby_loop",
        step_delay_s=0.0,
        dwell_seconds=0.0,
        max_laps=1,
        base_url="http://mock:8088",
        http_post=fake_post,
    )

    deadline = time.time() + 5.0
    while time.time() < deadline:
        status = service.get_patrol_status()
        if status["state"] in ("COMPLETED", "ERROR"):
            break
        time.sleep(0.05)

    final_status = service.get_patrol_status()
    assert final_status["state"] == "COMPLETED"
    assert any(cmd["command"] == "stop" for cmd in sent_commands)
    assert any(cmd["command"] == "left" for cmd in sent_commands)


def test_patrol_stops_safely_when_boxed_in_on_all_sides(tmp_path):
    from backend.services.vision_obstacle_service import VisionObstacleService

    store_file = tmp_path / "patrol_paths.json"
    vision = VisionObstacleService(stop_threshold_cm=15.0)
    vision.inject_obstacles([
        {"label": "person", "sector": "center", "distance_cm": 10.0},
        {"label": "chair", "sector": "left", "distance_cm": 15.0},
        {"label": "chair", "sector": "right", "distance_cm": 15.0},
    ])
    service = RobotPatrolService(store_path=store_file, obstacle_service=vision)

    service.start_recording("narrow_hall")
    service.record_command("forward", amount=40, speed=200)
    service.stop_recording(auto_close_loop=False, dwell_seconds=0.0, speed=200)

    def fake_post(url, json=None, timeout=5):
        return _FakeResponse(200, {"status": "ok"})

    service.start_patrol(
        name="narrow_hall",
        step_delay_s=0.0,
        dwell_seconds=0.0,
        max_laps=1,
        base_url="http://mock:8088",
        http_post=fake_post,
    )

    deadline = time.time() + 5.0
    while time.time() < deadline:
        g_status = service.get_guidance_status()
        if "all sides" in (g_status.get("obstacle_alert") or "").lower():
            break
        time.sleep(0.05)

    final_status = service.get_patrol_status()
    guidance_status = service.get_guidance_status()
    assert final_status["state"] in ("ERROR", "AVOIDING_OBSTACLE")
    assert "all sides" in (guidance_status.get("obstacle_alert") or "").lower()
    service.stop_patrol()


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


def test_dispatch_commands_avoids_obstacle_with_sidestep():
    from backend.services.robot_motion_service import RobotMotionService

    sent = []
    checks = iter([
        {"blocked": True, "left_clear": True, "right_clear": True},
        {"blocked": False, "left_clear": True, "right_clear": True},
    ])

    def fake_post(url, json=None, timeout=5):
        sent.append(json)
        return _FakeResponse(200, {"status": "ok", "pose": {"x_m": 0.5, "y_m": 0.0, "heading_deg": 0.0}})

    svc = RobotMotionService()
    res = svc.dispatch_commands(
        [{"command": "forward", "amount": 30, "speed": 150}],
        base_url="http://mock:8088",
        http_post=fake_post,
        obstacle_checker=lambda: next(checks, {"blocked": False}),
    )

    assert res["status"] == "dispatched"
    assert res["avoidance_count"] == 1
    assert [c["command"] for c in sent] == ["left", "forward", "right", "forward"]


def test_mock_bridge_summon_and_return_avoid_obstacles():
    import math

    state = MockDamanState()
    app = create_mock_bridge_app(state)
    client = TestClient(app)

    # Place an obstacle directly ahead at (0.8, 0.0) between robot (0, 0) and user (1.8, 0)
    client.post(
        "/sim/obstacles",
        json={"obstacles": [{"x_m": 0.8, "y_m": 0.0, "radius_m": 0.25, "label": "chair"}]},
    )

    summon_resp = client.post(
        "/sim/summon",
        json={
            "bearing_deg": 0.0,
            "estimated_distance_cm": 180.0,
            "stop_distance_cm": 15.0,
            "speed": 80,
            "gesture": "hands_up",
        },
    )
    assert summon_resp.status_code == 200
    snap = summon_resp.json()
    # Robot should have sidestepped (y != 0) and reached near the user at x ~ 1.65m
    assert any(abs(p["y_m"]) > 0.1 for p in snap["trail"])
    dist_to_user = math.hypot(snap["target_user"]["x_m"] - snap["pose"]["x_m"], snap["target_user"]["y_m"] - snap["pose"]["y_m"])
    assert dist_to_user <= 0.65

    # Now place obstacle on the return leg and return to anchor (0, 0, heading 0)
    client.post(
        "/sim/obstacles",
        json={"obstacles": [{"x_m": 0.8, "y_m": snap["pose"]["y_m"] * 0.5, "radius_m": 0.25, "label": "box"}]},
    )
    ret_resp = client.post("/sim/return", json={"speed": 120, "resume_patrol": False})
    assert ret_resp.status_code == 200
    ret_snap = ret_resp.json()
    dist_to_anchor = math.hypot(ret_snap["pose"]["x_m"], ret_snap["pose"]["y_m"])
    assert dist_to_anchor < 0.25
