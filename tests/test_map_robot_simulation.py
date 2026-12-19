"""
Unit tests verifying ftmk_map.html's upgraded IOI-style breadcrumb sampler,
architectural courtyard/stair/skybridge geometry helpers, and deltaTime
stair-climbing robot timeline synchronization.
"""

import json
import os
import subprocess
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_map_simulation_probe(cases):
    script = r"""
const fs = require("fs");
const html = fs.readFileSync("app/src/main/assets/ftmk_map.html", "utf8");

// Validate full inline script compiles cleanly in JS
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) throw new Error("Missing <script> tag");
new Function(scriptMatch[1]);

const s_graph = html.slice(html.indexOf("const PCT_TO_METERS ="), html.indexOf("const FTMK_ROOMS ="));
const s_rooms = html.slice(html.indexOf("const FTMK_ROOMS ="), html.indexOf("// 4. DIJKSTRA"));
const s_dijk = html.slice(html.indexOf("function buildAdjacency()"), html.indexOf("// 5. APPLICATION STATE"));
const s_fac_specs = html.slice(html.indexOf("const TOILET_SPECS ="), html.indexOf("const pathOnlyFacilities ="));
const s_push = `const pathOnlyFacilities = []; const window = {}; function makeRect() { return { pct: [] }; } const COMPACT_BLOCKS = []; const LVL_H = {1:[0],2:[4.5],3:[9],4:[13.5]};\n`
  + html.slice(html.indexOf("function pushGeneratedFacility("), html.indexOf("COMPACT_BLOCKS.forEach("));
const s_rect = html.slice(html.indexOf("function makePctRectPoints("), html.indexOf("function createSvgEl("));
const s_calc = html.slice(html.indexOf("function computePathSegmentTelemetry("), html.indexOf("function syncRoutePlannerInputs("));
const s_crumbs = html.slice(html.indexOf("function samplePolylineBreadcrumbs("), html.indexOf("function renderIoiRouteBreadcrumbs("));
const s_resolve = html.slice(html.indexOf("function resolveFacilityByName("), html.indexOf("// Global functions callable"));
const s_timeline = html.slice(html.indexOf("function buildRobotSimulationTimeline("), html.indexOf("function startRobotSimulation("));

const fn = new Function(
  "state",
  s_graph + "\n" + s_rooms + "\n" + s_dijk + "\n" + s_fac_specs + "\n" + s_push + "\n"
  + s_rect + "\n" + s_calc + "\n" + s_crumbs + "\n" + s_resolve + "\n" + s_timeline
  + "\nreturn { calculateFullRoute, resolveFacilityByName, samplePolylineBreadcrumbs, buildRobotSimulationTimeline, makePctRectPoints, window };"
);

const state = { startKey: "A1_LOBBY", startRoom: null, routeMode: "STAIRS" };
const api = fn(state);

const cases = JSON.parse(process.argv[1]);
const outputs = cases.map(([startName, destName, mode]) => {
  state.routeMode = mode || "STAIRS";
  state.startRoom = startName ? api.resolveFacilityByName(startName) : null;
  const room = api.resolveFacilityByName(destName);
  const routeData = api.calculateFullRoute(room);
  const timeline = api.buildRobotSimulationTimeline(routeData, room, state.routeMode, api.window.FTMK_STAIR_SPECS);
  const crumbs = api.samplePolylineBreadcrumbs(routeData.pts, 1.45, 4);
  return {
    totalMeters: routeData.totalMeters,
    rawTimelineMeters: Math.round(timeline.totalRawMeters),
    totalDuration: +timeline.totalDuration.toFixed(2),
    sameFloor: routeData.sameFloor,
    viaNode: routeData.viaNode,
    climbPhases: timeline.phases.filter(p => p.kind === "climb").map(p => ({
      fromFloor: p.fromFloor,
      toFloor: p.toFloor,
      mode: p.mode,
      hasStairSpec: Boolean(p.stairSpec),
      meters: p.meters
    })),
    walkPhaseCount: timeline.phases.filter(p => p.kind === "walk").length,
    crumbDots: crumbs.filter(c => c.kind === "dot").length,
    crumbChevrons: crumbs.filter(c => c.kind === "chevron").length
  };
});

console.log(JSON.stringify({
  stairSpecsCount: (api.window.FTMK_STAIR_SPECS || []).length,
  bridgeSpecsCount: (api.window.FTMK_BRIDGE_SPECS || []).length,
  courtyardPtsCount: api.makePctRectPoints(71.6, 66.8, 2.3, 14.0, -42).length,
  outputs
}));
"""
    proc = subprocess.run(
        ["node", "-e", script, json.dumps(cases)],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class TestMapVisualAndRobotSimulation(unittest.TestCase):
    def test_script_compiles_and_timeline_matches_route_distances(self):
        cases = [
            (None, "C-ACT", "STAIRS"),
            (None, "Network Lab 1", "STAIRS"),
            (None, "Robotics Lab", "STAIRS"),
            ("AI Lab 1", "Programming Lab 1", "STAIRS"),
            (None, "Seminar Hall", "LIFT"),
        ]
        res = _run_map_simulation_probe(cases)
        self.assertEqual(res["stairSpecsCount"], 15)
        self.assertEqual(res["bridgeSpecsCount"], 4)
        self.assertEqual(res["courtyardPtsCount"], 4)

        same_floor, net1, robotics, ai_to_prog, seminar_lift = res["outputs"]

        # 1. Same-floor direct route (Main Entrance -> C-ACT)
        self.assertTrue(same_floor["sameFloor"])
        self.assertEqual(same_floor["climbPhases"], [])
        self.assertEqual(same_floor["rawTimelineMeters"], same_floor["totalMeters"])
        self.assertGreater(same_floor["crumbDots"], 0)

        # 2. Ascending multi-floor climb (Main Entrance -> Network Lab 1, L1 -> L2 -> L3 via Tier 1 E1_CORRIDOR_2)
        self.assertFalse(net1["sameFloor"])
        self.assertEqual(net1["viaNode"], "E1_CORRIDOR_2")
        self.assertEqual(net1["rawTimelineMeters"], net1["totalMeters"])
        self.assertEqual(
            [(c["fromFloor"], c["toFloor"]) for c in net1["climbPhases"]],
            [(1, 2), (2, 3)],
        )
        self.assertTrue(all(c["hasStairSpec"] and c["mode"] == "STAIRS" for c in net1["climbPhases"]))

        # 2b. Ascending multi-floor climb with non-zero destination leg (Main Entrance -> Robotics Lab, L1 -> L2 -> L3)
        self.assertFalse(robotics["sameFloor"])
        self.assertEqual(robotics["viaNode"], "RW_MID_WC_B")
        self.assertEqual(robotics["rawTimelineMeters"], robotics["totalMeters"])
        self.assertEqual(
            [(c["fromFloor"], c["toFloor"]) for c in robotics["climbPhases"]],
            [(1, 2), (2, 3)],
        )
        self.assertTrue(all(c["hasStairSpec"] and c["mode"] == "STAIRS" for c in robotics["climbPhases"]))
        self.assertGreater(robotics["crumbDots"], 0)
        self.assertGreater(robotics["crumbChevrons"], 0)

        # 3. Descending multi-floor climb (AI Lab 1 L2 -> Programming Lab 1 L1)
        self.assertFalse(ai_to_prog["sameFloor"])
        self.assertEqual(ai_to_prog["rawTimelineMeters"], ai_to_prog["totalMeters"])
        self.assertEqual(
            [(c["fromFloor"], c["toFloor"]) for c in ai_to_prog["climbPhases"]],
            [(2, 1)],
        )
        self.assertTrue(ai_to_prog["climbPhases"][0]["hasStairSpec"])

        # 4. Lift mode (Main Entrance L1 -> Seminar Hall L4: L1 -> L2 -> L3 -> L4)
        self.assertFalse(seminar_lift["sameFloor"])
        self.assertEqual(seminar_lift["rawTimelineMeters"], seminar_lift["totalMeters"])
        self.assertEqual(
            [(c["fromFloor"], c["toFloor"]) for c in seminar_lift["climbPhases"]],
            [(1, 2), (2, 3), (3, 4)],
        )
        self.assertTrue(all(c["mode"] == "LIFT" for c in seminar_lift["climbPhases"]))

    def test_clean_floor_rendering_preserves_ui_and_distances(self):
        render_script = r"""
const fs = require("fs");
const html = fs.readFileSync("app/src/main/assets/ftmk_map.html", "utf8");

function makeNode(tag) {
  return {
    tagName: tag,
    attrs: {},
    children: [],
    style: {},
    textContent: "",
    setAttribute(k, v) { this.attrs[k] = String(v); },
    appendChild(child) { this.children.push(child); return child; },
    addEventListener() {}
  };
}
function collectNodes(root, out = []) {
  for (const c of root.children) {
    out.push(c);
    collectNodes(c, out);
  }
  return out;
}

const s_graph = html.slice(html.indexOf("const PCT_TO_METERS ="), html.indexOf("const FTMK_ROOMS ="));
const s_rooms = html.slice(html.indexOf("const FTMK_ROOMS ="), html.indexOf("// 4. DIJKSTRA"));
const s_geo = html.slice(html.indexOf("(function initFtmkGeoJson()"), html.indexOf("let state = {"));
const s_render = html.slice(
  html.indexOf("function makePctRectPoints("),
  html.indexOf("function renderGeoJson3DExtrusion()")
);

const window = {};
const document = { createElementNS: (_ns, tag) => makeNode(tag) };
const state = {
  activeFloor: 1,
  selectedRoom: null,
  startRoom: null,
  routeMode: "STAIRS",
  viewMode: "HYBRID_3D",
  is3D: true,
  tiltX: 52,
  rotateZ: 0
};

const fn = new Function(
  "window", "document", "state",
  s_graph + "\n" + s_rooms + "\n" + s_geo + "\n" + s_render + "\nreturn { renderSingleFloorGeoJson3D };"
);
const { renderSingleFloorGeoJson3D } = fn(window, document, state);

const slabGroup = makeNode("g");
const extrudeGroup = makeNode("g");
renderSingleFloorGeoJson3D(1, 0, slabGroup, extrudeGroup, true, false, null);

const slabNodes = collectNodes(slabGroup);
const extrudeNodes = collectNodes(extrudeGroup);

console.log(JSON.stringify({
  hasStairBanner: html.includes('id="stairTransitionBanner"'),
  hasFollowButton: html.includes('id="btnFollowCamera"'),
  hasSimProgress: html.includes('id="simProgressFill"'),
  hasRoutePathGroup: html.includes('id="routePathGroup"'),
  hasHeadingArrow: html.includes('id="robotHeadingArrow"'),
  slabEvenOddPaths: slabNodes.filter(n => n.tagName === "path" && n.attrs["fill-rule"] === "evenodd").length,
  slabCircles: slabNodes.filter(n => n.tagName === "circle").length,
  slabPolygons: slabNodes.filter(n => n.tagName === "polygon").length,
  slabTexts: slabNodes.filter(n => n.tagName === "text").map(n => n.textContent),
  skybridgeIcons: extrudeNodes.filter(n => n.tagName === "text" && n.textContent === "🌉").length,
  liftIcons: extrudeNodes.filter(n => n.tagName === "text" && n.textContent === "↕").length,
  stairPocketPolys: extrudeNodes.filter(n => n.tagName === "polygon" && (n.attrs.fill === "#f1f5f9" || n.attrs.fill === "#fef3c7")).length
}));
"""
        proc = subprocess.run(
            ["node", "-e", render_script],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=True,
        )
        res = json.loads(proc.stdout)

        # Kept UI controls & floating stair banner
        self.assertTrue(res["hasStairBanner"])
        self.assertTrue(res["hasFollowButton"])
        self.assertTrue(res["hasSimProgress"])
        self.assertTrue(res["hasRoutePathGroup"])
        self.assertTrue(res["hasHeadingArrow"])

        # Clean floor slab & corridor without middle courtyard cutout/plaza/trees
        self.assertEqual(res["slabEvenOddPaths"], 0)
        self.assertEqual(res["slabCircles"], 0)
        self.assertEqual(res["slabTexts"], [])
        self.assertGreaterEqual(res["slabPolygons"], 3)

        # Clean 3D map without skybridge boxes or drawn stair/lift boxes
        self.assertEqual(res["skybridgeIcons"], 0)
        self.assertEqual(res["liftIcons"], 0)
        self.assertEqual(res["stairPocketPolys"], 0)


if __name__ == "__main__":
    unittest.main()
