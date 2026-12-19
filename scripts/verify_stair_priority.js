const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const htmlPath = path.resolve(__dirname, "..", "app", "src", "main", "assets", "ftmk_map.html");
const html = fs.readFileSync(htmlPath, "utf8").replace(/\r\n/g, "\n");

function extractBlock(source, startMarker, endMarker) {
  const startIdx = source.indexOf(startMarker);
  if (startIdx === -1) {
    throw new Error("Start marker not found: " + startMarker);
  }
  const endIdx = source.indexOf(endMarker, startIdx);
  if (endIdx === -1) {
    throw new Error("End marker not found: " + endMarker);
  }
  return source.slice(startIdx, endIdx);
}

const graphAndRoomsCode = extractBlock(
  html,
  "const PCT_TO_METERS =",
  "// =========================================================================\n    // 5. APPLICATION STATE"
);

const routeFunctionsCode = extractBlock(
  html,
  "function computePathSegmentTelemetry(",
  "function syncRoutePlannerInputs("
);

const sandbox = {
  state: {
    startKey: "A1_LOBBY",
    startRoom: null,
    routeMode: "STAIRS"
  }
};

vm.createContext(sandbox);
vm.runInContext(graphAndRoomsCode + "\n" + routeFunctionsCode + "\nthis.FTMK_ROOMS = FTMK_ROOMS; this.STAIRWAY_NODES = STAIRWAY_NODES;", sandbox);

const aiLab1 = sandbox.FTMK_ROOMS.find(r => r.id === "A2_E2_2");
assert(aiLab1, "Expected A2_E2_2 (Artificial Intelligence Lab 1) in FTMK_ROOMS");

const mmLab2 = sandbox.FTMK_ROOMS.find(r => r.id === "A2_C1_3");
assert(mmLab2, "Expected A2_C1_3 (Multimedia Lab 2) in FTMK_ROOMS");

// 1. A1_LOBBY -> A2_E2_2 (Aras 2 AI Lab 1) in STAIRS mode must pick Tier 1 stair
sandbox.state.startKey = "A1_LOBBY";
sandbox.state.startRoom = null;
sandbox.state.routeMode = "STAIRS";
const routeRight = sandbox.calculateFullRoute(aiLab1);
console.log("Test 1 (A1_LOBBY -> A2_E2_2, STAIRS): viaNode =", routeRight.viaNode);
assert(
  ["RW_MID_WC_B", "RW_SOUTH_TOILET"].includes(routeRight.viaNode),
  `Expected Tier 1 stair (RW_MID_WC_B or RW_SOUTH_TOILET), got ${routeRight.viaNode}`
);

// 2. A1_CACT -> A2_C1_3 (Aras 2 Multimedia Lab 2) in STAIRS mode must pick Tier 1 stair
sandbox.state.startKey = "A1_CACT";
sandbox.state.startRoom = null;
sandbox.state.routeMode = "STAIRS";
const routeLeft = sandbox.calculateFullRoute(mmLab2);
console.log("Test 2 (A1_CACT -> A2_C1_3, STAIRS): viaNode =", routeLeft.viaNode);
assert(
  ["LW_J6", "LW_SOUTH_TOILET"].includes(routeLeft.viaNode),
  `Expected Tier 1 stair (LW_J6 or LW_SOUTH_TOILET), got ${routeLeft.viaNode}`
);

// 3. Multi-floor route in LIFT mode still uses HUB_A_LIFT
sandbox.state.startKey = "A1_LOBBY";
sandbox.state.startRoom = null;
sandbox.state.routeMode = "LIFT";
const routeLift = sandbox.calculateFullRoute(aiLab1);
console.log("Test 3 (A1_LOBBY -> A2_E2_2, LIFT): viaNode =", routeLift.viaNode);
assert.strictEqual(
  routeLift.viaNode,
  "HUB_A_LIFT",
  `Expected HUB_A_LIFT in LIFT mode, got ${routeLift.viaNode}`
);

console.log("All stair priority routing tests passed.");
