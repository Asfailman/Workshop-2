"""
TDD tests for DAMAN compatibility + ngrok backend connectivity and FastAPI backend seams.
"""

import os
import sys
import unittest

from fastapi.testclient import TestClient

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "module_1_back_end")
for path in (BACKEND_DIR, ROOT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from backend.main import app  # noqa: E402

NGROK_URL = "https://dazzling-endurance-huddle.ngrok-free.dev"


def _read(rel_path: str) -> str:
    with open(os.path.join(ROOT_DIR, rel_path), "r", encoding="utf-8") as f:
        return f.read()


class TestDamanNgrokConfigAndBackendSeam(unittest.TestCase):
    def test_ngrok_url_configured_with_fallback_and_daman_settings_preserved(self):
        gradle_props = _read("gradle.properties")
        active_lines = [
            line.strip()
            for line in gradle_props.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertIn(f"workshopBackendUrl={NGROK_URL}", active_lines)

        app_gradle = _read("app/build.gradle.kts")
        self.assertIn("compileSdk = 35", app_gradle)
        self.assertIn("minSdk = 23", app_gradle)
        self.assertIn("targetSdk = 35", app_gradle)
        self.assertIn(f'quotedProperty("workshopBackendUrl", "{NGROK_URL}")', app_gradle)
        self.assertIn('quotedProperty("speechLocale", "en-US")', app_gradle)

        api_service = _read("app/src/main/java/com/example/aiguidance_bot/data/ApiService.kt")
        self.assertIn(NGROK_URL, api_service)
        self.assertIn("BuildConfig.WORKSHOP_BACKEND_URL", api_service)
        self.assertIn("ifEmpty", api_service)
        self.assertIn('endpoint("query")', api_service)
        self.assertIn('endpoint("chat/voice")', api_service)

        manifest = _read("app/src/main/AndroidManifest.xml")
        self.assertIn("android.permission.ACCESS_LOCAL_NETWORK", manifest)
        self.assertIn("android.intent.action.TTS_SERVICE", manifest)

    def test_backend_health_and_navigation_query_seam(self):
        client = TestClient(app)

        health_res = client.get("/api/v1/health")
        self.assertEqual(health_res.status_code, 200)
        self.assertEqual(health_res.json().get("status"), "ok")

        query_res = client.post(
            "/api/v1/assistant/query",
            json={
                "session_id": "tdd_test_session",
                "message": "Bring me to AI Lab 1",
                "current_location_id": "MAIN_ENTRANCE",
            },
        )
        self.assertEqual(query_res.status_code, 200)
        body = query_res.json()
        self.assertTrue(body.get("reply"))
        self.assertEqual(body.get("destination_id"), "B_B_L2_AI_LAB_1")
        self.assertIsNotNone(body.get("route_info"))
        self.assertGreater(len(body["route_info"].get("steps") or []), 0)
        self.assertIsNotNone(body.get("handoff"))

        route_res = client.post(
            "/api/v1/route/",
            json={
                "start_id": "MAIN_ENTRANCE",
                "destination_id": "B_B_L2_AI_LAB_1",
            },
        )
        self.assertEqual(route_res.status_code, 200)
        self.assertEqual(route_res.json().get("status"), "success")


if __name__ == "__main__":
    unittest.main()
