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
  const lvlBlocks = stairBlocks.filter(f => f.properties.level === lvl);
  assert.strictEqual(
    lvlBlocks.length,
    stairSpecs.length,
    `Expected ${stairSpecs.length} extruded Stair 3D blocks on Aras ${lvl}, got ${lvlBlocks.length}`
  );

  const lvlRooms = sandbox.FTMK_ROOMS.filter(r => r.cat === "Stairs" && r.floor === lvl);
  assert.strictEqual(
    lvlRooms.length,
    stairSpecs.length,
    `Expected ${stairSpecs.length} Stair entries in FTMK_ROOMS on Aras ${lvl}, got ${lvlRooms.length}`
  );
}

// 3. Assert no Stairs block is relegated to pathOnlyFacilities
const pathOnly = sandbox.window.FTMK_PATH_FACILITIES || [];
const pathOnlyStairs = pathOnly.filter(entry => entry.cat === "Stairs");
assert.strictEqual(
  pathOnlyStairs.length,
  0,
  `Expected 0 Stairs entries in pathOnlyFacilities, got ${pathOnlyStairs.length}`
);

console.log(
  `All stair visibility checks passed (${stairBlocks.length} 3D stair blocks across Aras 1-4, 0 path-only stairs).`
);
