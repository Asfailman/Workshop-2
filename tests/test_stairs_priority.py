"""
Automated tests confirming multi-floor directions prioritize stairs rather than lifts.
"""

import asyncio
import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "module_1_back_end"))
sys.path.insert(0, ROOT_DIR)

from backend.services import assistant_service as assistant_service_mod
from backend.services.assistant_service import AssistantService


def _run_coro(coro):
    """Run deterministic fast-path coroutines without creating an OS event-loop socketpair."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    return asyncio.run(coro)


class TestStairsPriorityRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_rec_engine = assistant_service_mod.RecommendationEngine
        assistant_service_mod.RecommendationEngine = None
        cls.service = AssistantService()

    @classmethod
    def tearDownClass(cls):
        assistant_service_mod.RecommendationEngine = cls._orig_rec_engine

    def test_multi_floor_direction_uses_stairs_steps(self):
        res = _run_coro(self.service.handle_query("s1", "show direction from lobby to ai lab 1"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "B_B_L2_AI_LAB_1")
        step_types = [step["type"] for step in res["route_info"]["steps"]]
        self.assertIn("STAIRS", step_types)
        self.assertNotIn("LIFT", step_types)
        self.assertIn("stairs", res["reply"].lower())

    def test_direction_request_mentioning_lift_still_routes_via_stairs(self):
        res = _run_coro(self.service.handle_query("s2", "how to go to ai lab 1 using lift"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "B_B_L2_AI_LAB_1")
        step_types = [step["type"] for step in res["route_info"]["steps"]]
        self.assertIn("STAIRS", step_types)
        self.assertIn("prioritize using the stairs", res["reply"].lower())

    def test_from_origin_to_dest_mentioning_lift_routes_via_stairs(self):
        res = _run_coro(self.service.handle_query("s3", "from lobby to seminar hall using lift"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "B_A_L4_SEMINAR_HALL")
        step_types = [step["type"] for step in res["route_info"]["steps"]]
        self.assertIn("STAIRS", step_types)
        self.assertIn("prioritize using the stairs", res["reply"].lower())

    def test_standalone_lift_question_explains_stairs_only(self):
        res = _run_coro(self.service.handle_query("s4", "where is the lift?"))
        self.assertEqual(res["intent"], "FACILITY_INFO")
        self.assertIsNone(res["route_info"])
        self.assertIn("stairs", res["reply"].lower())


if __name__ == "__main__":
    unittest.main()
