"""
Parity tests verifying that chatbot directions and distances tally 100%
with the 3D interactive map (ftmk_map.html).
"""

import asyncio
import json
import os
import subprocess
import sys
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "module_1_back_end"))
sys.path.insert(0, ROOT_DIR)

from backend.knowledge_base.repository import KnowledgeBaseRepository
from backend.services import assistant_service as assistant_service_mod
from backend.services.assistant_service import AssistantService
from backend.services.routing_service import RoutingService


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    return asyncio.run(coro)


def _compute_3d_map_routes(pairs):
    """Run ftmk_map.html's actual calculateFullRoute in Node.js for direct comparison."""
    script = r"""
const fs = require("fs");
const html = fs.readFileSync("app/src/main/assets/ftmk_map.html", "utf8");
const s_graph = html.slice(html.indexOf("const PCT_TO_METERS ="), html.indexOf("const FTMK_ROOMS ="));
const s_rooms = html.slice(html.indexOf("const FTMK_ROOMS ="), html.indexOf("// 4. DIJKSTRA"));
const s_dijk = html.slice(html.indexOf("function buildAdjacency()"), html.indexOf("// 5. APPLICATION STATE"));
const s_fac_specs = html.slice(html.indexOf("const TOILET_SPECS ="), html.indexOf("const pathOnlyFacilities ="));
const s_push = `const pathOnlyFacilities = []; const window = {}; function makeRect() { return { pct: [] }; } const COMPACT_BLOCKS = []; const LVL_H = {1:[0],2:[4.5],3:[9],4:[13.5]};\n`
  + html.slice(html.indexOf("function pushGeneratedFacility("), html.indexOf("COMPACT_BLOCKS.forEach("));
const s_calc = html.slice(html.indexOf("function computePathSegmentTelemetry("), html.indexOf("function syncRoutePlannerInputs("));
const s_resolve = html.slice(html.indexOf("function resolveFacilityByName("), html.indexOf("// Global functions callable"));

const fn = new Function(
  "state",
  s_graph + "\n" + s_rooms + "\n" + s_dijk + "\n" + s_fac_specs + "\n" + s_push + "\n" + s_calc + "\n" + s_resolve
  + "\nreturn { PCT_TO_METERS, CORRIDOR_NODES, CORRIDOR_EDGES, STAIRWAY_NODES, calculateFullRoute, resolveFacilityByName };"
);
const state = { startKey: "A1_LOBBY", startRoom: null, routeMode: "STAIRS" };
const api = fn(state);

const pairs = JSON.parse(process.argv[1]);
const results = pairs.map(([s, d]) => {
  state.startRoom = s ? api.resolveFacilityByName(s) : null;
  const dest = api.resolveFacilityByName(d);
  const r = api.calculateFullRoute(dest);
  return {
    totalMeters: r.totalMeters,
    estSeconds: r.estSeconds,
    viaNode: r.viaNode,
    viaLabel: r.viaLabel,
    bridgeCrossings: r.bridgeCrossings,
    sameFloor: r.sameFloor
  };
});
console.log(JSON.stringify({
  pct_to_meters: api.PCT_TO_METERS,
  corridor_nodes: api.CORRIDOR_NODES,
  corridor_edges: api.CORRIDOR_EDGES,
  stairway_nodes: api.STAIRWAY_NODES,
  results
}));
"""
    proc = subprocess.run(
        ["node", "-e", script, json.dumps(pairs)],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class TestMapChatParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_rec_engine = assistant_service_mod.RecommendationEngine
        assistant_service_mod.RecommendationEngine = None
        cls.service = AssistantService()
        cls.routing = RoutingService()
        cls.repo = KnowledgeBaseRepository()

    @classmethod
    def tearDownClass(cls):
        assistant_service_mod.RecommendationEngine = cls._orig_rec_engine

    def test_all_locations_route_from_main_entrance_and_sum_step_distances(self):
        for loc in self.repo.get_all():
            loc_id = loc["id"]
            if loc_id == "MAIN_ENTRANCE":
                continue
            route = self.routing.get_shortest_route("MAIN_ENTRANCE", loc_id)
            self.assertEqual(route.get("status"), "success", msg=f"Failed route to {loc_id}: {route}")
            step_sum = sum(s["distance_meters"] for s in route["steps"])
            self.assertEqual(step_sum, route["total_distance"], msg=f"Step sum mismatch for {loc_id}")

    def test_chatbot_directions_and_distances_match_3d_map(self):
        cases = [
            ("show direction from lobby to ai lab 1", None, "AI Lab 1"),
            ("find near toilet in ai lab", "AI Lab 1", "Block B Level 2 Restroom"),
            ("find near toilet", None, "Block A Level 1 Restroom"),
            ("from vr lab to ai lab 1", "Virtual Reality Lab", "AI Lab 1"),
            ("from lobby to seminar hall", None, "Seminar Hall"),
            ("from bk 1 to robotics lab", "Lecture Room 1", "Robotics Lab"),
            ("from ai lab 1 to database lab 3", "AI Lab 1", "Database Lab 3"),
        ]
        map_data = _compute_3d_map_routes([(s, d) for _, s, d in cases])

        # Verify map_geometry.json stays synced with ftmk_map.html
        geo_path = os.path.join(
            ROOT_DIR, "module_1_back_end", "backend", "knowledge_base", "data", "map_geometry.json"
        )
        with open(geo_path, "r", encoding="utf-8") as f:
            geo = json.load(f)
        self.assertEqual(geo["pct_to_meters"], map_data["pct_to_meters"])
        self.assertEqual(geo["corridor_nodes"], map_data["corridor_nodes"])
        self.assertEqual(geo["corridor_edges"], map_data["corridor_edges"])
        self.assertEqual(geo["stairway_nodes"], map_data["stairway_nodes"])

        for idx, (query, _, _) in enumerate(cases):
            res = _run_coro(self.service.handle_query(f"p{idx}", query))
            self.assertEqual(res["intent"], "GUIDANCE_REQUEST", msg=query)
            ri = res["route_info"]
            mr = map_data["results"][idx]

            # Distance & ETA match
            self.assertEqual(ri["total_distance"], mr["totalMeters"], msg=f"Distance mismatch for '{query}'")
            self.assertEqual(ri["estimated_seconds"], mr["estSeconds"], msg=f"ETA seconds mismatch for '{query}'")

            # Stairwell parity for multi-floor routes
            stair_steps = [s for s in ri["steps"] if s["type"] == "STAIRS"]
            if mr["sameFloor"]:
                self.assertEqual(stair_steps, [], msg=f"Unexpected stairs on same floor for '{query}'")
            else:
                self.assertEqual(len(stair_steps), 1, msg=f"Expected 1 STAIRS transition for '{query}'")
                self.assertEqual(stair_steps[0]["node_id"], mr["viaNode"], msg=f"Stair node mismatch for '{query}'")
                self.assertEqual(stair_steps[0]["title"], mr["viaLabel"], msg=f"Stair label mismatch for '{query}'")

            # Bridge crossing parity
            self.assertEqual(ri["bridge_crossings"], mr["bridgeCrossings"], msg=f"Bridge mismatch for '{query}'")


if __name__ == "__main__":
    unittest.main()
