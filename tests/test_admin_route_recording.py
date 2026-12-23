import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "module_1_back_end"))

from backend.main import app  # noqa: E402
from backend.services.robot_patrol_service import RobotPatrolService, robot_patrol_service  # noqa: E402


def test_point_to_point_route_recording_and_reverse(tmp_path):
    store_file = tmp_path / "patrol_paths.json"
    svc = RobotPatrolService(store_path=store_file)

    status = svc.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        start_name="Artificial Intelligence Lab 1",
        end_id="ai_lab_4",
        end_name="Artificial Intelligence Lab 4",
    )
    assert status["recording"] is True
    assert status["route_type"] == "point_to_point"

    svc.record_command("forward", 30, 200)
    svc.record_command("left", 90, 200)
    svc.record_command("forward", 20, 200)

    saved = svc.stop_recording(auto_close_loop=False, generate_reverse=True, speed=200)
    assert saved["route_type"] == "point_to_point"
    assert saved["auto_closed_to_start"] is False
    assert saved["start_id"] == "ai_lab_1"
    assert saved["end_id"] == "ai_lab_4"
    assert saved["command_count"] == 3
    assert saved["reverse_route_name"] == "Artificial Intelligence Lab 4 to Artificial Intelligence Lab 1"

    routes = svc.list_routes()
    assert len(routes) == 2

    fwd = svc.find_route("ai_lab_1", "ai_lab_4")
    rev = svc.find_route("ai_lab_4", "ai_lab_1")
    assert fwd is not None
    assert rev is not None

    # Reverse route: 180 deg turn (two 90-deg turns) + reversed forward/right/forward
    rev_cmds = rev["commands"]
    assert rev_cmds[0]["command"] == "right" and rev_cmds[0]["amount"] == 90
    assert rev_cmds[1]["command"] == "right" and rev_cmds[1]["amount"] == 90
    assert rev_cmds[2] == {"command": "forward", "amount": 20, "speed": 200}
    assert rev_cmds[3] == {"command": "right", "amount": 90, "speed": 200}
    assert rev_cmds[4] == {"command": "forward", "amount": 30, "speed": 200}


def test_robot_routes_api_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(robot_patrol_service, "store_path", tmp_path / "api_routes.json")
    robot_patrol_service.cancel_recording()

    client = TestClient(app)

    r_start = client.post(
        "/api/v1/robot/routes/record/start",
        json={
            "start_id": "ai_lab_1",
            "start_name": "AI Lab 1",
            "end_id": "ai_lab_4",
            "end_name": "AI Lab 4",
        },
    )
    assert r_start.status_code == 200
    assert r_start.json()["recording"] is True

    r_cmd = client.post(
        "/api/v1/robot/routes/record/command",
        json={"command": "forward", "amount": 25, "speed": 200},
    )
    assert r_cmd.status_code == 200
    assert r_cmd.json()["recorded_command_count"] == 1

    r_stop = client.post(
        "/api/v1/robot/routes/record/stop",
        json={"generate_reverse": False, "speed": 200},
    )
    assert r_stop.status_code == 200
    assert r_stop.json()["name"] == "AI Lab 1 to AI Lab 4"

    r_list = client.get("/api/v1/robot/routes", params={"start_id": "ai_lab_1", "end_id": "ai_lab_4"})
    assert r_list.status_code == 200
    routes = r_list.json()["routes"]
    assert len(routes) == 1
    assert routes[0]["total_distance_m"] == 0.25

    r_del = client.delete("/api/v1/robot/routes/AI Lab 1 to AI Lab 4")
    assert r_del.status_code == 200


def test_user_guidance_prefers_recorded_route_and_runs_to_completion(tmp_path, monkeypatch):
    monkeypatch.setattr(robot_patrol_service, "store_path", tmp_path / "guidance_routes.json")
    robot_patrol_service.cancel_recording()

    # Record AI Lab 1 -> AI Lab 4
    robot_patrol_service.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        start_name="AI Lab 1",
        end_id="ai_lab_4",
        end_name="AI Lab 4",
    )
    robot_patrol_service.record_command("forward", 30, 200)
    robot_patrol_service.record_command("forward", 20, 200)
    robot_patrol_service.stop_recording(auto_close_loop=False, generate_reverse=False)

    dispatched = []

    class DummyResp:
        status_code = 200

        def json(self):
            return {"status": "ok"}

    def fake_post(url, json=None, timeout=5):
        dispatched.append(json)
        return DummyResp()

    # Verify dry_run resolves to the recorded route
    dry = robot_patrol_service.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        dry_run=True,
    )
    assert dry["dry_run"] is True
    assert dry["guidance"]["source"] == "recorded_route"
    assert dry["guidance"]["route_name"] == "AI Lab 1 to AI Lab 4"
    assert len(dry["commands"]) == 2

    # Execute guidance with fake BridgeServer POST (single leg)
    robot_patrol_service.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        step_delay_s=0.0,
        auto_return=False,
        http_post=fake_post,
    )
    if robot_patrol_service._runner_thread is not None:
        robot_patrol_service._runner_thread.join(timeout=3.0)

    status = robot_patrol_service.get_guidance_status()
    assert status["state"] == "COMPLETED"
    assert status["progress_pct"] == 100
    assert status["guidance"]["source"] == "recorded_route"
    assert [c["command"] for c in dispatched] == ["stop", "forward", "forward", "stop"]


def test_user_guidance_api_dry_run_and_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(robot_patrol_service, "store_path", tmp_path / "guidance_api.json")
    robot_patrol_service.cancel_recording()

    client = TestClient(app)

    # Without any recorded route, dry_run falls back to Dijkstra map routing
    r_dry = client.post(
        "/api/v1/robot/guidance/start",
        json={
            "start_id": "B_B_L2_AI_LAB_1",
            "destination_id": "B_B_L2_AI_LAB_4",
            "dry_run": True,
        },
    )
    assert r_dry.status_code == 200
    data = r_dry.json()
    assert data["guidance"]["source"] == "dijkstra_map"
    assert len(data["commands"]) >= 1

    r_status = client.get("/api/v1/robot/guidance/status")
    assert r_status.status_code == 200
    assert "state" in r_status.json()


def test_only_one_route_allowed_per_start_and_end_pair(tmp_path):
    svc = RobotPatrolService(store_path=tmp_path / "unique_routes.json")

    # First recording for ai_lab_1 -> ai_lab_4
    svc.start_recording(
        name="Route A",
        route_type="point_to_point",
        start_id="ai_lab_1",
        end_id="ai_lab_4",
    )
    svc.record_command("forward", 20, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=False)

    # Second recording for the exact same start & end with a different name
    svc.start_recording(
        name="Route B (Updated)",
        route_type="point_to_point",
        start_id="ai_lab_1",
        end_id="ai_lab_4",
    )
    svc.record_command("forward", 40, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=False)

    routes = svc.list_routes(start_id="ai_lab_1", end_id="ai_lab_4")
    assert len(routes) == 1
    assert routes[0]["name"] == "Route B (Updated)"
    assert routes[0]["total_distance_m"] == 0.4


def test_user_guidance_auto_return_runs_back_path(tmp_path):
    svc = RobotPatrolService(store_path=tmp_path / "auto_return_routes.json")
    svc.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        start_name="AI Lab 1",
        end_id="ai_lab_4",
        end_name="AI Lab 4",
    )
    svc.record_command("forward", 30, 200)
    svc.record_command("left", 90, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=True, speed=200)

    dispatched = []

    class DummyResp:
        status_code = 200

        def json(self):
            return {"status": "ok"}

    def fake_post(url, json=None, timeout=5):
        dispatched.append(json)
        return DummyResp()

    svc.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        step_delay_s=0.0,
        auto_return=True,
        return_dwell_s=0.0,
        http_post=fake_post,
    )
    if svc._runner_thread is not None:
        svc._runner_thread.join(timeout=3.0)

    status = svc.get_guidance_status()
    assert status["state"] == "COMPLETED"
    assert status["phase"] == "COMPLETED"
    assert status["guidance"]["auto_return"] is True

    cmds = [c["command"] for c in dispatched]
    # Initial stop -> forward leg (forward, left) -> stop at destination -> reverse leg (right, right, right, forward) -> final stop
    assert cmds == ["stop", "forward", "left", "stop", "right", "right", "right", "forward", "stop"]
