from pathlib import Path
import sys

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.services.reeman_loop_service import ReemanLoopService


def _make_service(tmp_path: Path) -> ReemanLoopService:
    return ReemanLoopService(
        tour_file=tmp_path / "speaking_tour.json",
        loop_file=tmp_path / "loop_patrol.json",
        tour_saves_file=tmp_path / "speaking_tour_saves.json",
        loop_saves_file=tmp_path / "loop_patrol_saves.json",
    )


def test_loop_saves_crud_lifecycle(tmp_path: Path):
    svc = _make_service(tmp_path)
    pts_a = [{"name": "W1", "x": 1.0, "y": 2.0, "theta_deg": 0.0}]
    pts_b = [
        {"name": "W1", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
        {"name": "W2", "x": 5.0, "y": 6.0, "theta_deg": 180.0},
    ]

    saved_a = svc.save_loop_save("Morning Patrol", pts_a)
    saved_b = svc.save_loop_save("Night Patrol", pts_b)
    assert saved_a["id"] != saved_b["id"]
    assert saved_a["name"] == "Morning Patrol"
    assert len(saved_a["points"]) == 1
    assert saved_a["updated_at"]

    all_saves = svc.list_loop_saves()
    assert [s["name"] for s in all_saves] == ["Morning Patrol", "Night Patrol"]

    updated_a = svc.update_loop_save(saved_a["id"], name="Day Patrol")
    assert updated_a["id"] == saved_a["id"]
    assert updated_a["name"] == "Day Patrol"
    assert len(updated_a["points"]) == 1

    # Updating via save_loop_save with save_id preserves id
    overwritten = svc.save_loop_save("Day Patrol v2", pts_b, save_id=saved_a["id"])
    assert overwritten["id"] == saved_a["id"]
    assert overwritten["name"] == "Day Patrol v2"
    assert len(overwritten["points"]) == 2

    assert svc.delete_loop_save(saved_b["id"]) is True
    remaining = svc.list_loop_saves()
    assert [s["id"] for s in remaining] == [saved_a["id"]]


def test_speaking_saves_crud_lifecycle(tmp_path: Path):
    svc = _make_service(tmp_path)
    path_pts = [{"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0}]
    info_pts = [
        {
            "name": "Lab A",
            "x": 1.0,
            "y": 0.5,
            "speech_text": "Welcome to Lab A",
            "trigger_radius_m": 1.2,
        }
    ]

    saved = svc.save_speaking_save("Lab Tour", path_pts, info_pts)
    assert saved["name"] == "Lab Tour"
    assert len(saved["path_points"]) == 1
    assert len(saved["info_points"]) == 1
    assert saved["info_points"][0]["speech_text"] == "Welcome to Lab A"

    updated = svc.update_speaking_save(saved["id"], name="FTMK Tour", info_points=[])
    assert updated["id"] == saved["id"]
    assert updated["name"] == "FTMK Tour"
    assert len(updated["path_points"]) == 1
    assert updated["info_points"] == []

    assert svc.delete_speaking_save(saved["id"]) is True
    assert svc.list_speaking_saves() == []


def test_save_rejects_blank_name(tmp_path: Path):
    svc = _make_service(tmp_path)
    pts = [{"name": "W1", "x": 0.0, "y": 0.0, "theta_deg": 0.0}]

    with pytest.raises(ValueError):
        svc.save_loop_save("   ", pts)

    with pytest.raises(ValueError):
        svc.save_speaking_save("", pts, [])


def test_update_and_delete_missing_id(tmp_path: Path):
    svc = _make_service(tmp_path)

    with pytest.raises(KeyError):
        svc.update_loop_save("does-not-exist", name="X")

    with pytest.raises(KeyError):
        svc.update_speaking_save("does-not-exist", name="Y")

    assert svc.delete_loop_save("does-not-exist") is False
    assert svc.delete_speaking_save("does-not-exist") is False


def test_corrupt_or_missing_saves_file_returns_empty(tmp_path: Path):
    svc = _make_service(tmp_path)
    assert svc.list_loop_saves() == []
    assert svc.list_speaking_saves() == []

    (tmp_path / "loop_patrol_saves.json").write_text("{not valid json", encoding="utf-8")
    (tmp_path / "speaking_tour_saves.json").write_text("[]", encoding="utf-8")

    assert svc.list_loop_saves() == []
    assert svc.list_speaking_saves() == []


def test_named_save_endpoints_round_trip(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.services import reeman_loop_service as loop_module

    test_service = _make_service(tmp_path)
    monkeypatch.setattr(loop_module, "reeman_loop_service", test_service)
    client = TestClient(app)

    # Loop create -> list -> rename -> delete
    r_create = client.post(
        "/api/v1/robot/reeman/loop-path/saves",
        json={"name": "Morning Loop", "points": [{"name": "W1", "x": 1.0, "y": 2.0, "theta_deg": 0.0}]},
    )
    assert r_create.status_code == 200
    loop_id = r_create.json()["save"]["id"]

    r_list = client.get("/api/v1/robot/reeman/loop-path/saves")
    assert r_list.status_code == 200
    assert len(r_list.json()["saves"]) == 1

    r_patch = client.patch(
        f"/api/v1/robot/reeman/loop-path/saves/{loop_id}",
        json={"name": "Afternoon Loop"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["save"]["name"] == "Afternoon Loop"

    r_blank = client.post(
        "/api/v1/robot/reeman/loop-path/saves",
        json={"name": "   ", "points": []},
    )
    assert r_blank.status_code in (400, 422)

    assert client.patch("/api/v1/robot/reeman/loop-path/saves/missing", json={"name": "X"}).status_code == 404
    assert client.delete("/api/v1/robot/reeman/loop-path/saves/missing").status_code == 404

    r_del = client.delete(f"/api/v1/robot/reeman/loop-path/saves/{loop_id}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True

    # Speaking create -> list -> rename -> delete
    rs_create = client.post(
        "/api/v1/robot/reeman/speaking-tour/saves",
        json={
            "name": "Lab Tour",
            "path_points": [{"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0}],
            "info_points": [
                {"name": "Info1", "x": 1.0, "y": 1.0, "speech_text": "Hello", "trigger_radius_m": 1.2}
            ],
        },
    )
    assert rs_create.status_code == 200
    sp_id = rs_create.json()["save"]["id"]

    assert len(client.get("/api/v1/robot/reeman/speaking-tour/saves").json()["saves"]) == 1
    assert client.patch(f"/api/v1/robot/reeman/speaking-tour/saves/{sp_id}", json={"name": "Open Day"}).json()["save"]["name"] == "Open Day"
    assert client.patch("/api/v1/robot/reeman/speaking-tour/saves/missing", json={"name": "X"}).status_code == 404
    assert client.delete("/api/v1/robot/reeman/speaking-tour/saves/missing").status_code == 404
    assert client.delete(f"/api/v1/robot/reeman/speaking-tour/saves/{sp_id}").status_code == 200
