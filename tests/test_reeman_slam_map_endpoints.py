import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import robot_motion_service


class _FakeResponse:
    def __init__(self, ok=True, status_code=200, payload=None):
        self.ok = ok
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class TestReemanSlamMapEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_get_map_laser_and_walls(self):
        sample_map = {
            "width": 320,
            "height": 224,
            "resolution": 0.05,
            "origin_x": -8.0,
            "origin_y": -5.0,
            "image_url": "data:image/png;base64,AAA",
        }
        with patch.object(robot_motion_service, "get_reeman_map", return_value=sample_map), \
             patch.object(robot_motion_service, "get_reeman_laser", return_value={"coordinates": [[1.0, 2.0]]}), \
             patch.object(robot_motion_service, "get_reeman_walls", return_value={"coordinates": [[0.5, 0.5], [1.5, 0.5]]}):
            r_map = self.client.get("/api/v1/robot/map")
            self.assertEqual(r_map.status_code, 200)
            self.assertEqual(r_map.json()["map"]["width"], 320)

            r_laser = self.client.get("/api/v1/robot/laser")
            self.assertEqual(r_laser.status_code, 200)
            self.assertEqual(r_laser.json()["coordinates"], [[1.0, 2.0]])

            r_walls = self.client.get("/api/v1/robot/walls")
            self.assertEqual(r_walls.status_code, 200)
            self.assertEqual(len(r_walls.json()["coordinates"]), 2)

    def test_get_map_returns_502_when_unavailable(self):
        with patch.object(robot_motion_service, "get_reeman_map", return_value=None):
            r_map = self.client.get("/api/v1/robot/map")
            self.assertEqual(r_map.status_code, 502)

    def test_mode_save_map_and_save_position(self):
        with patch.object(robot_motion_service, "set_reeman_mode", return_value={"status": "ok"}) as m_mode, \
             patch.object(robot_motion_service, "save_reeman_map", return_value={"status": "ok"}) as m_save, \
             patch.object(robot_motion_service, "save_reeman_position", return_value={"status": "ok"}) as m_pos:
            r1 = self.client.post("/api/v1/robot/mode", json={"mode": 1})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json()["mode"]["status"], "ok")
            m_mode.assert_called_once_with(1)

            r2 = self.client.post("/api/v1/robot/map/save")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json()["save_map"]["status"], "ok")
            m_save.assert_called_once()

            r3 = self.client.post(
                "/api/v1/robot/positions",
                json={"name": "Lobby", "x": 1.2, "y": 3.4, "theta_deg": 90.0},
            )
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(r3.json()["positions"]["status"], "ok")
            m_pos.assert_called_once_with("Lobby", 1.2, 3.4, 90.0)

    def test_mode_validation_rejects_invalid_values(self):
        for bad_mode in (0, 3, -1, "build", True):
            resp = self.client.post("/api/v1/robot/mode", json={"mode": bad_mode})
            self.assertEqual(resp.status_code, 422, f"Expected 422 for mode={bad_mode!r}")

    def test_service_get_reeman_map_falls_back_to_history_map(self):
        calls = []

        def fake_get(url, timeout=5):
            calls.append(url)
            if url.endswith("/reeman/map"):
                return _FakeResponse(ok=False, status_code=404, payload={})
            if url.endswith("/reeman/history_map"):
                return _FakeResponse(
                    ok=True,
                    status_code=200,
                    payload={
                        "maps": [
                            {
                                "name": "abc123",
                                "map": {"width": 320, "height": 224, "image_url": "data:image/png;base64,XYZ"},
                            }
                        ]
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        result = robot_motion_service.get_reeman_map(base_url="http://192.168.0.238", http_get=fake_get)
        self.assertIsNotNone(result)
        self.assertEqual(result["width"], 320)
        self.assertEqual(
            calls,
            ["http://192.168.0.238/reeman/map", "http://192.168.0.238/reeman/history_map"],
        )

    def test_service_laser_walls_mode_save_and_position_proxy_calls(self):
        get_calls = []
        post_calls = []

        def fake_get(url, timeout=3):
            get_calls.append(url)
            if url.endswith("/reeman/laser"):
                return _FakeResponse(ok=True, payload={"coordinates": [[1.1, 2.2]]})
            if url.endswith("/reeman/restrict_layer"):
                return _FakeResponse(ok=True, payload={"coordinates": [[3.3, 4.4]]})
            return _FakeResponse(ok=False, status_code=404, payload={})

        def fake_post(url, json=None, timeout=5):
            post_calls.append((url, json))
            return _FakeResponse(ok=True, status_code=200, payload={})

        laser = robot_motion_service.get_reeman_laser(base_url="http://192.168.0.238", http_get=fake_get)
        walls = robot_motion_service.get_reeman_walls(base_url="http://192.168.0.238", http_get=fake_get)
        self.assertEqual(laser, {"coordinates": [[1.1, 2.2]]})
        self.assertEqual(walls, {"coordinates": [[3.3, 4.4]]})
        self.assertEqual(
            get_calls,
            ["http://192.168.0.238/reeman/laser", "http://192.168.0.238/reeman/restrict_layer"],
        )

        mode_res = robot_motion_service.set_reeman_mode(2, base_url="http://192.168.0.238", http_post=fake_post)
        save_res = robot_motion_service.save_reeman_map(base_url="http://192.168.0.238", http_post=fake_post)
        pos_res = robot_motion_service.save_reeman_position(
            "Point_D", 1.25, -2.5, 90.0, base_url="http://192.168.0.238", http_post=fake_post
        )

        self.assertEqual(mode_res["status"], "ok")
        self.assertEqual(save_res["status"], "ok")
        self.assertEqual(pos_res["status"], "ok")
        self.assertEqual(post_calls[0], ("http://192.168.0.238/cmd/set_mode", {"mode": 2}))
        self.assertEqual(post_calls[1], ("http://192.168.0.238/cmd/save_map", {}))
        self.assertEqual(post_calls[2][0], "http://192.168.0.238/cmd/android_target")
        self.assertEqual(post_calls[2][1], {"Point_D": ["1.25", "-2.50", "90.00"]})

        with self.assertRaises(ValueError):
            robot_motion_service.set_reeman_mode(3, base_url="http://192.168.0.238", http_post=fake_post)

    def test_named_maps_save_list_rename_apply_and_delete_endpoints(self):
        with patch.object(
            robot_motion_service,
            "list_reeman_maps",
            return_value={"active_map": "m1", "maps": [{"id": "m1", "alias": "AI Lab 4", "is_active": True}]},
        ) as m_list, patch.object(
            robot_motion_service,
            "save_named_reeman_map",
            return_value={"status": "ok", "id": "m1", "alias": "AI Lab 4"},
        ) as m_save, patch.object(
            robot_motion_service,
            "apply_reeman_map",
            return_value={"status": "ok"},
        ) as m_apply, patch.object(
            robot_motion_service,
            "rename_reeman_map",
            return_value={"status": "ok", "id": "m1", "alias": "AI Lab 2"},
        ) as m_rename, patch.object(
            robot_motion_service,
            "delete_reeman_map",
            return_value={"status": "ok", "id": "m1", "deleted_backup": True},
        ) as m_delete:
            r_list = self.client.get("/api/v1/robot/maps")
            self.assertEqual(r_list.status_code, 200)
            self.assertEqual(r_list.json()["active_map"], "m1")
            m_list.assert_called_once()

            r_save = self.client.post("/api/v1/robot/maps/save", json={"name": "AI Lab 4"})
            self.assertEqual(r_save.status_code, 200)
            self.assertEqual(r_save.json()["alias"], "AI Lab 4")
            m_save.assert_called_once_with("AI Lab 4")

            r_apply = self.client.post("/api/v1/robot/maps/apply", json={"name": "m1"})
            self.assertEqual(r_apply.status_code, 200)
            self.assertEqual(r_apply.json()["apply_map"]["status"], "ok")
            m_apply.assert_called_once_with("m1")

            r_rename = self.client.post("/api/v1/robot/maps/rename", json={"name": "m1", "alias": "AI Lab 2"})
            self.assertEqual(r_rename.status_code, 200)
            self.assertEqual(r_rename.json()["alias"], "AI Lab 2")
            m_rename.assert_called_once_with("m1", "AI Lab 2")

            r_del = self.client.delete("/api/v1/robot/maps/m1?delete_backup=true")
            self.assertEqual(r_del.status_code, 200)
            self.assertTrue(r_del.json()["deleted_backup"])
            m_delete.assert_called_once_with("m1", delete_backup=True)

    def test_named_maps_reject_blank_names(self):
        r_save = self.client.post("/api/v1/robot/maps/save", json={"name": "   "})
        self.assertEqual(r_save.status_code, 400)

        r_rename = self.client.post("/api/v1/robot/maps/rename", json={"name": "id1", "alias": "   "})
        self.assertEqual(r_rename.status_code, 400)

    def test_service_save_named_map_writes_backup_and_merges_with_robot(self):
        png_bytes = b"\x89PNG\r\n\x1a\nfake"
        b64_png = base64.b64encode(png_bytes).decode("ascii")

        def fake_get(url, timeout=5):
            if url.endswith("/reeman/current_map"):
                return _FakeResponse(ok=True, payload={"name": "map_robot_1"})
            if url.endswith("/reeman/map"):
                return _FakeResponse(
                    ok=True,
                    payload={
                        "width": 320,
                        "height": 224,
                        "resolution": 0.05,
                        "origin_x": -8.0,
                        "origin_y": -5.0,
                        "image_url": f"data:image/png;base64,{b64_png}",
                    },
                )
            if url.endswith("/reeman/history_map"):
                return _FakeResponse(
                    ok=True,
                    payload={
                        "maps": [
                            {
                                "name": "map_robot_1",
                                "alias": "",
                                "map": {"width": 320, "height": 224, "resolution": 0.05},
                            }
                        ]
                    },
                )
            return _FakeResponse(ok=False, status_code=404, payload={})

        def fake_post(url, json=None, timeout=5):
            return _FakeResponse(ok=True, status_code=200, payload={})

        with tempfile.TemporaryDirectory() as tmp:
            backup_dir = Path(tmp)
            # Create a backup-only map to verify merging
            only_backup = backup_dir / "old_lab"
            only_backup.mkdir(parents=True)
            (only_backup / "metadata.json").write_text(
                json.dumps({"id": "old_lab", "name": "old_lab", "alias": "AI Lab 1", "width": 200, "height": 150}),
                encoding="utf-8",
            )

            res = robot_motion_service.save_named_reeman_map(
                "AI Lab 4",
                base_url="http://192.168.0.238",
                http_get=fake_get,
                http_post=fake_post,
                backup_dir=backup_dir,
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["id"], "map_robot_1")
            saved_dir = backup_dir / "map_robot_1"
            self.assertTrue((saved_dir / "map.png").exists())
            self.assertEqual((saved_dir / "map.png").read_bytes(), png_bytes)
            meta = json.loads((saved_dir / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["alias"], "AI Lab 4")
            self.assertTrue(meta["has_image"])

            listed = robot_motion_service.list_reeman_maps(
                base_url="http://192.168.0.238",
                http_get=fake_get,
                backup_dir=backup_dir,
            )
            by_id = {m["id"]: m for m in listed["maps"]}
            self.assertEqual(by_id["map_robot_1"]["source"], "both")
            self.assertTrue(by_id["map_robot_1"]["is_active"])
            self.assertTrue(by_id["map_robot_1"]["has_backup"])
            self.assertEqual(by_id["map_robot_1"]["alias"], "AI Lab 4")
            self.assertEqual(by_id["old_lab"]["source"], "backup")

    def test_service_save_named_map_preserves_backup_alias_when_rename_fails(self):
        def fake_get(url, timeout=5):
            if url.endswith("/reeman/current_map"):
                return _FakeResponse(ok=True, payload={"name": "map_fw_err"})
            if url.endswith("/reeman/map"):
                return _FakeResponse(ok=True, payload={"width": 100, "height": 80, "resolution": 0.05})
            return _FakeResponse(ok=False, status_code=404, payload={})

        def fake_post(url, json=None, timeout=5):
            if url.endswith("/cmd/rename_map"):
                return _FakeResponse(ok=False, status_code=500, payload={"error": "unsupported"})
            return _FakeResponse(ok=True, status_code=200, payload={})

        with tempfile.TemporaryDirectory() as tmp:
            backup_dir = Path(tmp)
            res = robot_motion_service.save_named_reeman_map(
                "AI Lab 4",
                base_url="http://192.168.0.238",
                http_get=fake_get,
                http_post=fake_post,
                backup_dir=backup_dir,
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["rename_result"]["status"], "error")
            meta = json.loads((backup_dir / "map_fw_err" / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["alias"], "AI Lab 4")

    def test_service_delete_map_respects_delete_backup_flag(self):
        def fake_post(url, json=None, timeout=5):
            return _FakeResponse(ok=True, status_code=200, payload={})

        with tempfile.TemporaryDirectory() as tmp:
            backup_dir = Path(tmp)
            target = backup_dir / "map_del"
            target.mkdir(parents=True)
            (target / "metadata.json").write_text(
                json.dumps({"id": "map_del", "name": "map_del", "alias": "Temp Lab"}),
                encoding="utf-8",
            )

            robot_motion_service.delete_reeman_map(
                "map_del",
                delete_backup=False,
                base_url="http://192.168.0.238",
                http_post=fake_post,
                backup_dir=backup_dir,
            )
            self.assertTrue(target.exists())

            robot_motion_service.delete_reeman_map(
                "map_del",
                delete_backup=True,
                base_url="http://192.168.0.238",
                http_post=fake_post,
                backup_dir=backup_dir,
            )
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
