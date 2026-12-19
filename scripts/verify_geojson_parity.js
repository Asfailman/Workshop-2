const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const htmlPath = path.resolve(__dirname, "..", "app", "src", "main", "assets", "ftmk_map.html");
const geojsonPath = path.resolve(__dirname, "..", "app", "src", "main", "assets", "ftmk_map.geojson");

const html = fs.readFileSync(htmlPath, "utf8").replace(/\r\n/g, "\n");
const geojson = JSON.parse(fs.readFileSync(geojsonPath, "utf8"));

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

// 1. Validate ftmk_map.geojson is a FeatureCollection with features across floors 1-4
assert.strictEqual(geojson.type, "FeatureCollection", "ftmk_map.geojson must be a FeatureCollection");
assert(Array.isArray(geojson.features), "ftmk_map.geojson.features must be an array");
for (let lvl = 1; lvl <= 4; lvl++) {
  const lvlFeatures = geojson.features.filter(f => f.properties && f.properties.level === lvl);
  assert(lvlFeatures.length > 0, `Expected features on Aras ${lvl} in ftmk_map.geojson`);
}

// Extract FTMK_GEOJSON from ftmk_map.html
const geoInitCode = extractBlock(
  html,
  "const PCT_TO_METERS =",
  "// Allow Android Studio WebView or external callers to load custom GeoJSON"
);

const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(geoInitCode + "\nthis.FTMK_ROOMS = FTMK_ROOMS;", sandbox);

const htmlGeoJson = sandbox.window.FTMK_GEOJSON;
assert(htmlGeoJson && Array.isArray(htmlGeoJson.features), "Expected window.FTMK_GEOJSON.features in ftmk_map.html");

// 2. Every Stairs and Toilets facility_block in FTMK_GEOJSON has a matching feature in ftmk_map.geojson
//    with identical level, category, and coordinates (within 0.001 tolerance).
const htmlFacilities = htmlGeoJson.features.filter(
  f => f.properties && f.properties.feature_type === "facility_block" &&
       (f.properties.category === "Stairs" || f.properties.category === "Toilets")
);
assert(htmlFacilities.length > 0, "Expected Stairs and Toilets facility_block features in FTMK_GEOJSON");

const geojsonById = new Map();
geojson.features.forEach(f => {
  if (f.properties && f.properties.id) {
    geojsonById.set(f.properties.id, f);
  }
});

function assertCoordsClose(actual, expected, label) {
  assert.strictEqual(actual.length, expected.length, `${label}: coordinate ring length mismatch`);
  for (let i = 0; i < expected.length; i++) {
    assert.strictEqual(actual[i].length, expected[i].length, `${label}: point ${i} length mismatch`);
    for (let j = 0; j < expected[i].length; j++) {
      const diff = Math.abs(actual[i][j] - expected[i][j]);
      assert(
        diff <= 0.001,
        `${label}: coordinate[${i}][${j}] diff ${diff} > 0.001 (geojson=${actual[i][j]}, html=${expected[i][j]})`
      );
    }
  }
}

htmlFacilities.forEach(hf => {
  const gf = geojsonById.get(hf.properties.id);
  assert(gf, `Missing feature ${hf.properties.id} (${hf.properties.category}) in ftmk_map.geojson`);
  assert.strictEqual(gf.properties.level, hf.properties.level, `${hf.properties.id}: level mismatch`);
  assert.strictEqual(gf.properties.category, hf.properties.category, `${hf.properties.id}: category mismatch`);
  assertCoordsClose(
    gf.geometry.coordinates[0],
    hf.geometry.coordinates[0],
    hf.properties.id
  );
});

// 3. All room names (name) in FTMK_GEOJSON are preserved in ftmk_map.geojson, and feature count matches
const htmlNames = new Set(
  htmlGeoJson.features
    .filter(f => f.properties && f.properties.feature_type === "room" && f.properties.name)
    .map(f => `${f.properties.level}::${f.properties.name}`)
);
const geoNames = new Set(
  geojson.features
    .filter(f => f.properties && f.properties.feature_type === "room" && f.properties.name)
    .map(f => `${f.properties.level}::${f.properties.name}`)
);

htmlNames.forEach(key => {
  assert(geoNames.has(key), `Room ${key} from ftmk_map.html missing in ftmk_map.geojson`);
});
geoNames.forEach(key => {
  assert(htmlNames.has(key), `Extra room ${key} in ftmk_map.geojson not in ftmk_map.html`);
});

assert.strictEqual(
  geojson.features.length,
  htmlGeoJson.features.length,
  `Feature count mismatch: ftmk_map.geojson has ${geojson.features.length}, ftmk_map.html FTMK_GEOJSON has ${htmlGeoJson.features.length}`
);

// 4. Verify Aras 4 core wings exist & match, and removed Aras 4 hall blocks stay absent
const requiredAras4Wings = ["A4_B_1", "A4_B_2", "A4_D_1", "A4_D_2"];
requiredAras4Wings.forEach(wingId => {
  const hf = htmlGeoJson.features.find(f => f.properties && f.properties.id === wingId);
  const gf = geojsonById.get(wingId);
  assert(hf, `Missing Aras 4 wing ${wingId} in ftmk_map.html FTMK_GEOJSON`);
  assert(gf, `Missing Aras 4 wing ${wingId} in ftmk_map.geojson`);
  assert.strictEqual(hf.properties.level, 4, `${wingId}: expected level 4 in ftmk_map.html`);
  assert.strictEqual(gf.properties.level, 4, `${wingId}: expected level 4 in ftmk_map.geojson`);
  assertCoordsClose(gf.geometry.coordinates[0], hf.geometry.coordinates[0], wingId);
});
const removedAras4Halls = ["A4_C1_HALL", "A4_C1_NECK", "A4_C2_HALL", "A4_E1_HALL_1", "A4_E1_HALL_2", "A4_E2_HALL_1", "A4_E2_HALL_2"];
removedAras4Halls.forEach(hallId => {
  assert(!geojsonById.has(hallId), `Expected removed Aras 4 hall ${hallId} to be absent from ftmk_map.geojson`);
});

const summaryMatch = html.match(/id="geoJsonSummaryText">([^<]+)</);
assert(summaryMatch && summaryMatch[1].indexOf(String(geojson.features.length)) !== -1,
  `#geoJsonSummaryText does not mention ${geojson.features.length} features`);

console.log(
  `GeoJSON parity passed: ${geojson.features.length} features synced across Aras 1-4 (${htmlFacilities.length} Stairs/Toilets 3D blocks, ${htmlNames.size} rooms, ${requiredAras4Wings.length} Aras 4 wings).`
);
