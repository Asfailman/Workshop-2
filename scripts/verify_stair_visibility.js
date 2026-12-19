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

// 1. Assert #categoryChips includes a button with data-cat="Stairs"
const chipsBlock = extractBlock(html, 'id="categoryChips"', "</div>");
assert(
  /<button\b[^>]*data-cat="Stairs"[^>]*>/i.test(chipsBlock),
  'Expected #categoryChips to include a <button> with data-cat="Stairs"'
);

// 2. Run initFtmkGeoJson in VM sandbox to verify COMPACT_BLOCKS / FTMK_GEOJSON & FTMK_ROOMS
const geoInitCode = extractBlock(
  html,
  "const PCT_TO_METERS =",
  "// Allow Android Studio WebView or external callers to load custom GeoJSON"
);

const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(geoInitCode + "\nthis.FTMK_ROOMS = FTMK_ROOMS;", sandbox);

const stairSpecs = sandbox.window.FTMK_STAIR_SPECS || [];
assert(stairSpecs.length > 0, "Expected FTMK_STAIR_SPECS to be non-empty");

const geoFeatures = (sandbox.window.FTMK_GEOJSON && sandbox.window.FTMK_GEOJSON.features) || [];
const stairBlocks = geoFeatures.filter(
  f => f.properties && f.properties.category === "Stairs" && f.properties.feature_type === "facility_block"
);

for (let lvl = 1; lvl <= 4; lvl++) {
  const expectedForLvl = stairSpecs.filter(s => !s.levels || s.levels.indexOf(lvl) !== -1).length;
  const lvlBlocks = stairBlocks.filter(f => f.properties.level === lvl);
  assert.strictEqual(
    lvlBlocks.length,
    expectedForLvl,
    `Expected ${expectedForLvl} extruded Stair 3D blocks on Aras ${lvl}, got ${lvlBlocks.length}`
  );

  const lvlRooms = sandbox.FTMK_ROOMS.filter(r => r.cat === "Stairs" && r.floor === lvl);
  assert.strictEqual(
    lvlRooms.length,
    expectedForLvl,
    `Expected ${expectedForLvl} Stair entries in FTMK_ROOMS on Aras ${lvl}, got ${lvlRooms.length}`
  );
}

// 2b. Assert Block A middle stair (FAC_STAIRS_A) is removed (14 stairwells total, 9 on Aras 4)
assert.strictEqual(
  stairSpecs.length,
  14,
  `Expected 14 stairwells in STAIR_SPECS (no Block A middle stair), got ${stairSpecs.length}`
);
const blockAStairs = stairBlocks.filter(f => f.properties.id.indexOf("FAC_STAIRS_A") !== -1);
assert.strictEqual(
  blockAStairs.length,
  0,
  `Expected 0 FAC_STAIRS_A blocks in Block A middle, got ${blockAStairs.length}`
);

// 2c. Assert Block E south-upper stair (L3_FAC_STAIRS_E_S) does not overlap A3_B_2 / A4_B_2 (BLOK E)
const a3b2 = geoFeatures.find(f => f.properties && f.properties.id === "A3_B_2");
const stairsES = geoFeatures.find(f => f.properties && f.properties.id === "L3_FAC_STAIRS_E_S");
assert(a3b2 && stairsES, "Expected A3_B_2 and L3_FAC_STAIRS_E_S to exist");
const poly = a3b2.properties.pct_coordinates;
function pointInPoly(px, py, pts) {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const xi = pts[i][0], yi = pts[i][1];
    const xj = pts[j][0], yj = pts[j][1];
    const intersect = ((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi) + xi);
    if (intersect) inside = !inside;
  }
  return inside;
}
assert(
  !pointInPoly(stairsES.properties.cx, stairsES.properties.cy, poly),
  `Expected L3_FAC_STAIRS_E_S (${stairsES.properties.cx}, ${stairsES.properties.cy}) not to overlap A3_B_2 (BLOK E)`
);
assert(
  geoFeatures.some(f => f.properties && f.properties.id === "L4_FAC_STAIRS_D_S"),
  "Expected blue-circled L4_FAC_STAIRS_D_S to remain on Aras 4"
);
assert(
  geoFeatures.some(f => f.properties && f.properties.id === "L1_FAC_TOILET_C_MID"),
  "Expected L1_FAC_TOILET_C_MID to be present on Aras 1-3"
);

// 3. Assert no Stairs block is relegated to pathOnlyFacilities
const pathOnly = sandbox.window.FTMK_PATH_FACILITIES || [];
const pathOnlyStairs = pathOnly.filter(entry => entry.cat === "Stairs");
assert.strictEqual(
  pathOnlyStairs.length,
  0,
  `Expected 0 Stairs entries in pathOnlyFacilities, got ${pathOnlyStairs.length}`
);

// 4. Assert #facilityLegend includes tappable Toilets and Stairs buttons
const legendBlock = extractBlock(html, 'id="facilityLegend"', "</div>");
assert(
  /<button\b[^>]*data-legend-cat="Stairs"[^>]*>/i.test(legendBlock),
  'Expected #facilityLegend to include a tappable <button> with data-legend-cat="Stairs"'
);
assert(
  /<button\b[^>]*data-legend-cat="Toilets"[^>]*>/i.test(legendBlock),
  'Expected #facilityLegend to include a tappable <button> with data-legend-cat="Toilets"'
);

// 5. Assert resolveFacilityByName resolves stair queries across floors
const resolveCode = extractBlock(
  html,
  "function resolveFacilityByName(",
  "// Global functions callable"
);
vm.runInContext(resolveCode + "\nthis.resolveFacilityByName = resolveFacilityByName;", sandbox);
const stairDefault = sandbox.resolveFacilityByName("stairs");
assert(stairDefault && stairDefault.cat === "Stairs" && stairDefault.floor === 1,
  `Expected resolveFacilityByName("stairs") to return Aras 1 Stairs, got ${JSON.stringify(stairDefault)}`);
const stairL3BlockB = sandbox.resolveFacilityByName("block b stairs level 3");
assert(stairL3BlockB && stairL3BlockB.id === "L3_FAC_STAIRS_B_MID",
  `Expected resolveFacilityByName("block b stairs level 3") -> L3_FAC_STAIRS_B_MID, got ${JSON.stringify(stairL3BlockB)}`);

// 6. Assert temporary Arrange mode UI is cleaned up after baking overrides
assert(
  html.indexOf('id="btnToggleArrange"') === -1 && html.indexOf('id="arrangePanel"') === -1,
  "Expected temporary #btnToggleArrange and #arrangePanel to be removed"
);

console.log(
  `All stair visibility checks passed (${stairBlocks.length} 3D stair blocks across Aras 1-4, 0 path-only stairs, legend toggles & stair lookup verified).`
);
