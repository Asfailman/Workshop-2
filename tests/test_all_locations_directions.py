"""
Exhaustive per-location chatbot direction test suite across all 125 locations in locations.json,
plus targeted regression checks for Network Lab 1/2, bilingual room/facility names,
navigation phrasings, and floor-accurate step descriptions.
"""

import asyncio
import os
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "module_1_back_end"))
sys.path.insert(0, ROOT_DIR)

from backend.knowledge_base.repository import KnowledgeBaseRepository
from backend.services import assistant_service as assistant_service_mod
from backend.services.assistant_service import AssistantService


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    return asyncio.run(coro)


def _split_bilingual_names(name: str):
    """Split bilingual 'Malay / English' names on '/' outside parentheses."""
    parts = []
    buf = []
    depth = 0
    for ch in name:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch == "/" and depth == 0:
            segment = "".join(buf).strip()
            if segment:
                parts.append(segment)
            buf = []
        else:
            buf.append(ch)
    segment = "".join(buf).strip()
    if segment:
        parts.append(segment)
    return parts


class TestAllLocationsDirections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_rec_engine = assistant_service_mod.RecommendationEngine
        assistant_service_mod.RecommendationEngine = None
        cls.service = AssistantService()
        cls.repo = KnowledgeBaseRepository()

    @classmethod
    def tearDownClass(cls):
        assistant_service_mod.RecommendationEngine = cls._orig_rec_engine

    def test_every_location_in_knowledge_base_one_by_one(self):
        locs = self.repo.get_all()
        self.assertEqual(len(locs), 125)

        for loc in locs:
            loc_id = loc["id"]
            parts = _split_bilingual_names(loc["name"])
            for part in parts:
                for prefix in ("show ", "show direction to ", "take me to "):
                    query = f"{prefix}{part}"
                    res = _run_coro(self.service.handle_query(f"all_{loc_id}_{prefix}", query))
                    self.assertIsNotNone(res, msg=f"Null response for {query}")
                    self.assertEqual(
                        res["destination_id"],
                        loc_id,
                        msg=f"Wrong destination for '{query}' (expected {loc_id}, got {res.get('destination_id')})",
                    )
                    self.assertEqual(
                        res["intent"],
                        "GUIDANCE_REQUEST",
                        msg=f"Expected GUIDANCE_REQUEST for '{query}', got {res.get('intent')}",
                    )
                    if loc_id == "MAIN_ENTRANCE":
                        self.assertEqual(res["handoff"]["type"], "ARRIVED")
                    else:
                        ri = res["route_info"]
                        self.assertIsNotNone(ri, msg=f"Missing route_info for '{query}'")
                        self.assertEqual(ri["status"], "success")
                        self.assertEqual(
                            sum(s["distance_meters"] for s in ri["steps"]),
                            ri["total_distance"],
                            msg=f"Step sum mismatch for '{query}'",
                        )
                        joined_inst = " ".join(ri["instructions"]).lower()
                        self.assertNotIn("lift", joined_inst, msg=f"Lift leaked in '{query}': {joined_inst}")

    def test_all_unique_room_aliases_resolve_accurately(self):
        for loc in self.repo.get_all():
            if loc.get("category") in ("toilet", "stairs", "bridge", "surau"):
                continue
            loc_id = loc["id"]
            for alias in loc.get("aliases", []):
                query = f"show {alias}"
                res = _run_coro(self.service.handle_query(f"alias_{loc_id}_{alias}", query))
                self.assertEqual(
                    res["destination_id"],
                    loc_id,
                    msg=f"Alias mismatch for '{query}' (expected {loc_id}, got {res.get('destination_id')})",
                )
                self.assertEqual(
                    res["intent"],
                    "GUIDANCE_REQUEST",
                    msg=f"Expected GUIDANCE_REQUEST for '{query}', got {res.get('intent')}",
                )

    def test_network_lab_1_and_2_all_phrasings(self):
        net1_queries = [
            "show network lab 1",
            "please show network lab 1",
            "can you show network lab 1",
            "show me network lab 1",
            "show direction network lab 1",
            "show direction to network lab 1",
            "direction network lab 1",
            "give me direction to network lab 1",
            "guide me network lab 1",
            "i want to go to network lab 1",
            "how can i get network lab 1",
            "show network 1",
            "show net lab 1",
            "show makmal rangkaian 1",
            "show network lab",
            "show net lab",
            "show network lab one",
            "show network lab 1 1",
        ]
        for q in net1_queries:
            res = _run_coro(self.service.handle_query(f"n1_{q}", q))
            self.assertEqual(res["destination_id"], "B_C_L3_NETWORK_LAB_1", msg=f"Failed for '{q}'")
            self.assertEqual(res["intent"], "GUIDANCE_REQUEST", msg=f"Not GUIDANCE_REQUEST for '{q}'")
            self.assertIsNotNone(res["route_info"], msg=f"No route_info for '{q}'")
            # Level 3 Network Lab 1 must use Level 3 bridge wording, not Level 2's AI Lab 3 - Database Lab 3
            joined = " ".join(res["route_info"]["instructions"])
            self.assertIn("SKK Lab", joined, msg=f"Expected Level 3 bridge label in '{q}': {joined}")
            self.assertNotIn("AI Lab 3", joined, msg=f"Stale Level 2 bridge label in '{q}': {joined}")

        for q in ("show network lab 2", "show net lab 2", "show network 2", "take me to network lab 2"):
            res = _run_coro(self.service.handle_query(f"n2_{q}", q))
            self.assertEqual(res["destination_id"], "B_C_L2_NETWORK_LAB_2", msg=f"Failed for '{q}'")
            self.assertEqual(res["intent"], "GUIDANCE_REQUEST", msg=f"Not GUIDANCE_REQUEST for '{q}'")
            self.assertIsNotNone(res["route_info"], msg=f"No route_info for '{q}'")

    def test_unnumbered_labs_and_bilingual_edge_cases(self):
        cases = [
            ("show database lab", "B_C_L2_DATABASE_LAB_1"),
            ("show multimedia lab", "B_D_L2_MULTIMEDIA_LAB_1"),
            ("show bilik kuliah", "B_C_L1_LECTURE_ROOM_1"),
            ("show programming lab", "B_B_L1_PROGRAMMING_LAB_1"),
            ("show ai lab", "B_B_L2_AI_LAB_1"),
            ("show Bilik Bincang Pentadbiran", "B_A_L3_ADMINISTRATIVE_DISCUSSION_ROOM"),
            ("show Discussion Room Level 3", "B_A_L3_ADMINISTRATIVE_DISCUSSION_ROOM"),
            ("show Discussion Area", "B_A_L2_DISCUSSION_ROOM"),
            ("show Bilik C-Act", "B_C_L2_C_ACT_ROOM"),
            ("show C-ACT", "B_A_L1_C_ACT"),
            ("take me to Tandas Aras 2 Blok A", "TOILET_BLOCK_A_L2"),
            ("take me to Tangga Aras 1 Blok B", "STAIRS_BLOCK_B_L1"),
            ("take me to Tandas Aras 1 Blok B", "TOILET_BLOCK_B_L1"),
        ]
        for q, expected_id in cases:
            res = _run_coro(self.service.handle_query(f"edge_{q}", q))
            self.assertEqual(res["destination_id"], expected_id, msg=f"Failed for '{q}': {res}")
            self.assertEqual(res["intent"], "GUIDANCE_REQUEST", msg=f"Not GUIDANCE_REQUEST for '{q}'")

    def test_where_is_remains_location_query_and_floor_overview_preserved(self):
        res_where = _run_coro(self.service.handle_query("w1", "where is network lab 1"))
        self.assertEqual(res_where["destination_id"], "B_C_L3_NETWORK_LAB_1")
        self.assertEqual(res_where["intent"], "LOCATION_QUERY")
        self.assertIsNone(res_where["route_info"])

        res_lvl = _run_coro(self.service.handle_query("w2", "what is on level 2"))
        self.assertEqual(res_lvl["intent"], "FACILITY_INFO")
        self.assertIsNone(res_lvl["destination_id"])

        res_blk = _run_coro(self.service.handle_query("w3", "show blocks"))
        self.assertEqual(res_blk["intent"], "LOCATION_QUERY")
        self.assertIsNone(res_blk["destination_id"])


if __name__ == "__main__":
    unittest.main()
