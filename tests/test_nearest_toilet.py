"""
Automated tests for nearest-toilet and anchor-relative toilet routing.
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
    # Fallback if coroutine actually suspended on async I/O
    return asyncio.run(coro)


class TestNearestToiletRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Skip loading the heavy embedding model inside RecommendationEngine during unit tests
        cls._orig_rec_engine = assistant_service_mod.RecommendationEngine
        assistant_service_mod.RecommendationEngine = None
        cls.service = AssistantService()

    @classmethod
    def tearDownClass(cls):
        assistant_service_mod.RecommendationEngine = cls._orig_rec_engine

    def test_find_near_toilet_in_ai_lab(self):
        res = _run_coro(self.service.handle_query("u1", "find near toilet in ai lab"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["type"], "NAVIGATION")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")
        self.assertEqual(res["route_info"]["start"], "AI Lab 1")
        self.assertEqual(res["route_info"]["destination"], "Block B Level 2 Restroom")
        self.assertEqual(res["route_info"]["total_distance"], 9)

    def test_find_nearest_toilet_in_ai_lab(self):
        res = _run_coro(self.service.handle_query("u2", "find nearest toilet in ai lab"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")

    def test_take_me_to_nearest_toilet_in_ai_lab(self):
        res = _run_coro(self.service.handle_query("u3", "take me to nearest toilet in ai lab"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")

    def test_where_is_nearest_toilet_from_ai_lab_1(self):
        res = _run_coro(self.service.handle_query("u4", "where is the nearest toilet from ai lab 1"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")

    def test_toilet_near_ai_lab_2(self):
        res = _run_coro(self.service.handle_query("u5", "toilet near ai lab 2"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_2")
        self.assertEqual(res["route_info"]["total_distance"], 17)

    def test_from_ai_lab_1_to_nearest_toilet(self):
        res = _run_coro(self.service.handle_query("u6", "from ai lab 1 to nearest toilet"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")

    def test_from_ai_lab_1_to_toilet(self):
        res = _run_coro(self.service.handle_query("u7", "from ai lab 1 to toilet"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_B_L2")
        self.assertEqual(res["handoff"]["start_id"], "B_B_L2_AI_LAB_1")

    def test_find_near_toilet_without_anchor_uses_current_loc(self):
        res = _run_coro(self.service.handle_query("u8", "find near toilet"))
        self.assertEqual(res["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res["destination_id"], "TOILET_BLOCK_A_L1")
        self.assertEqual(res["handoff"]["start_id"], "MAIN_ENTRANCE")
        self.assertNotIn("does not exist", res["reply"])

    def test_find_near_toilet_in_other_blocks(self):
        res_c = _run_coro(self.service.handle_query("u9", "find near toilet in bk 1"))
        self.assertEqual(res_c["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res_c["destination_id"], "TOILET_BLOCK_C_L1")
        self.assertEqual(res_c["handoff"]["start_id"], "B_C_L1_LECTURE_ROOM_1")

        res_d = _run_coro(self.service.handle_query("u10", "find near toilet in vr lab"))
        self.assertEqual(res_d["intent"], "GUIDANCE_REQUEST")
        self.assertEqual(res_d["destination_id"], "TOILET_BLOCK_D_L3")
        self.assertEqual(res_d["handoff"]["start_id"], "B_D_L3_VIRTUAL_REALITY_LAB")

    def test_unknown_anchor_does_not_silently_default_to_lobby_directions(self):
        res = _run_coro(self.service.handle_query("u11", "find near toilet in kernel room"))
        self.assertEqual(res["intent"], "LOCATION_QUERY")
        self.assertIsNone(res["route_info"])
        self.assertIn("kernel room", res["reply"].lower())

    def test_regressions_proximity_and_non_existent(self):
        res_prox = _run_coro(self.service.handle_query("u12", "is ai lab 1 near bk1?"))
        self.assertEqual(res_prox["intent"], "FACILITY_INFO")
        self.assertIn("different blocks", res_prox["reply"].lower())

        res_bad = _run_coro(self.service.handle_query("u13", "find near toilet in ai lab 6"))
        self.assertEqual(res_bad["intent"], "LOCATION_QUERY")
        self.assertIn("does not exist", res_bad["reply"].lower())


if __name__ == "__main__":
    unittest.main()
