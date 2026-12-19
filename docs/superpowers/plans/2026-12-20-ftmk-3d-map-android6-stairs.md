# FTMK 3D Map: Android 6 UI Fix, Stair Priority & Visibility, and Exact Plan Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix disappearing UI buttons inside the 3D map on Android 6 (API 23), prioritize mid/south wing staircases over main-entrance stairs, render staircases visibly on the 3D map, and align all room, stair, and toilet 3D footprints floor-by-floor to the 4 architectural CAD floor plans and PDFs.

**Architecture:** All 3D map UI, CSS, routing, and geometry live in the self-contained `app/src/main/assets/ftmk_map.html` (with `app/src/main/assets/ftmk_map.geojson` synced from it) loaded by `InteractiveMapActivity.kt` inside an Android `WebView`. We replace the external Tailwind CDN with inline Android 6–compatible CSS, audit JS syntax for API 23 WebView compatibility, implement two-tier stair routing in `calculateFullRoute()`, enable 3D extrusion + category filtering for `Stairs`, and update Aras 1–4 polygons/coordinates to match the 4 CAD/PDF floor plans.

**Tech Stack:** HTML5 / CSS3 / Vanilla JS (Android 6 WebView / Chrome 50+ compatible), GeoJSON, Android XML layouts (`minSdk = 23`), Node.js for automated HTML/JS/GeoJSON verification, Gradle (`gradlew.bat`) for Android build verification.

**Spec:** [2026-12-20-ftmk-3d-map-android6-stairs-design.md](file:///c:/UTeMLocal/Sem%205/Workshop%202/Workshop-2/docs/superpowers/specs/2026-12-20-ftmk-3d-map-android6-stairs-design.md)

## Global Constraints
- `minSdk = 23` (Android 6.0 Marshmallow) in `app/build.gradle.kts`.
- `ftmk_map.html` must work completely offline inside Android `WebView` (`file:///android_asset/ftmk_map.html`) with no external CDN scripts or stylesheets.
- No CSS features broken on Android 6 WebView: no `gap` on flex/grid, no `backdrop-filter`/`backdrop-blur`, no `inset: 0` shorthand without fallback, no Tailwind v3 `rgb(... / alpha)` syntax.
- No ES2017+/ES2020+ JS syntax (`?.`, `??`, `Object.entries`/`values`, `Array.prototype.flat`).
- Stair and toilet locations must match the 4-page FTMK Aras 1–4 PDF plans and 4 architectural CAD floor plans exactly (no manual shifting), while preserving all existing room names.

## Review Focus
- **Offline Android 6 WebView with zero network:** External `<script src="https://cdn.tailwindcss.com/...">` or Google Fonts links must not block rendering or leave buttons unstyled/invisible.
- **Hidden/collapsed buttons on narrow mobile screens:** Floating bars, category chips, `btnModeStairs`, `btnModeLift`, `btnToggle3D`, and zoom/rotate buttons must all have non-zero width/height, visible contrast, and clickability at `360x640` viewport.
- **Multi-floor route from Block A Lobby to any Block B/C/D/E room:** Must route via Tier 1 (Blue-tier mid/south wing stairs) rather than `HUB_A_LIFT` when in `STAIRS` mode, and only fall back to Tier 2 (`HUB_A_LIFT` / upper-wing stairs) if no Tier 1 stair is reachable.
- **Stair visibility & filtering:** Tapping the `🪜 Stairs` filter chip or viewing any floor (Aras 1–4) must display 3D extruded stair blocks and `🪜` pins/labels at exact plan positions without breaking `Toilets` or `Surau` blocks.
- **GeoJSON & HTML parity:** `ftmk_map.geojson` feature count, IDs, categories (`Stairs`, `Toilets`, rooms), and coordinates must stay 100% in sync with `ftmk_map.html`.

---

### Task 1: Replace Tailwind CDN with Android 6–Safe Inline CSS & Audit JS Syntax

**Files:**
- Modify: `app/src/main/assets/ftmk_map.html:1-450` (and JS syntax audit across `ftmk_map.html`)
- Modify: `app/src/main/res/layout/activity_interactive_map.xml`
- Modify: `app/src/main/res/layout/activity_ftmk_map.xml`
- Test: `scripts/verify_ftmk_map_android6.js` (Node.js verification script)

**Interfaces:**
- Produces: Self-contained `<style>` block in `ftmk_map.html` covering all layout, button, card, chip, and modal classes; Android 6–safe JS; API 23–safe `paddingLeft`/`Right`/`Top`/`Bottom` in map XML layouts.

- [ ] **Step 1: Write the failing Android 6 compatibility check script**

Create `scripts/verify_ftmk_map_android6.js` asserting:
1. `ftmk_map.html` does not contain `cdn.tailwindcss.com` or `fonts.googleapis.com`.
2. `ftmk_map.html` inline `<script>` parses cleanly and does not use `?.`, `??`, `.flat(`, `Object.entries(`, or `Object.values(`.
3. `ftmk_map.html` `<style>` does not rely on `backdrop-filter` or `gap:` inside flex/grid rules, and defines explicit styles for `.bg-slate-900`, `.bg-sky-600`, `.bg-amber-600`, `.bg-emerald-600`, `.cat-chip`, `#btnToggle3D`, `#btnModeStairs`, `#btnModeLift`, `#bottomActionBar`, `#geoJsonModal`.
4. `activity_interactive_map.xml` and `activity_ftmk_map.xml` do not contain `android:paddingHorizontal` or `android:paddingVertical`.

- [ ] **Step 2: Run the check script to verify it fails**

Run: `node scripts/verify_ftmk_map_android6.js`
Expected: FAIL reporting `cdn.tailwindcss.com` present and `paddingHorizontal`/`paddingVertical` present.

- [ ] **Step 3: Remove Tailwind CDN & Google Fonts from `ftmk_map.html`, add complete inline Android 6–safe CSS, and audit JS syntax**

Replace `<script src="https://cdn.tailwindcss.com/3.4.17"></script>` and external font link with explicit CSS rules for every utility class used in `ftmk_map.html` (using `margin-right`/`margin-bottom` instead of `gap`, `rgba(...)` instead of `backdrop-blur`, explicit `display: inline-flex`/`flex`, `background-color`, `color`, `border-radius`, `padding`, `font-size`, `font-weight`, `z-index`). Ensure every `<button>` has explicit visible styling so none disappear on Android 6 WebView. Replace any ES2017+/ES2020+ syntax in `<script>` if found.

- [ ] **Step 4: Replace `paddingHorizontal` and `paddingVertical` in `activity_interactive_map.xml` and `activity_ftmk_map.xml`**

Replace with explicit `android:paddingStart`/`paddingEnd` (or `paddingLeft`/`paddingRight`) and `android:paddingTop`/`paddingBottom` for API 23 compatibility.

- [ ] **Step 5: Run verification script and confirm pass**

Run: `node scripts/verify_ftmk_map_android6.js`
Expected: PASS (exit code 0).

- [ ] **Step 6: Commit**

```bash
git add app/src/main/assets/ftmk_map.html app/src/main/res/layout/activity_interactive_map.xml app/src/main/res/layout/activity_ftmk_map.xml scripts/verify_ftmk_map_android6.js
git commit -m "fix: replace Tailwind CDN with Android 6-safe inline CSS and XML paddings"
```

---

### Task 2: Two-Tier Stair Priority Routing (Blue-Tier Preferred, Red-Tier Fallback)

**Files:**
- Modify: `app/src/main/assets/ftmk_map.html` (`STAIRWAY_NODES` and `calculateFullRoute(room)`)
- Test: `scripts/verify_stair_priority.js`

**Interfaces:**
- Consumes: `CORRIDOR_NODES`, `CORRIDOR_EDGES`, `shortestCorridorPath(a, b)`, `measureCorridorPct(nodes)`.
- Produces: `STAIRWAY_NODES` with `tier: 1 | 2` (`1` = Blue-tier mid/south wing stairs: `RW_MID_WC_B`, `RW_SOUTH_TOILET`, `E1_CORRIDOR_2`, `E1_LR1_DOOR`, `LW_J6`, `LW_SOUTH_TOILET`; `2` = Red-tier upper/main-entrance stairs: `HUB_A_LIFT`, `RW_J1`, `RW_J3`, `RW_J4`, `LW_J1`, `LW_J3`, `LW_J4`) and updated `calculateFullRoute(room)` selecting shortest Tier 1 path before falling back to Tier 2.

- [ ] **Step 1: Write the failing stair-priority verification test**

Create `scripts/verify_stair_priority.js` that extracts the routing graph and `calculateFullRoute` logic from `ftmk_map.html` and asserts:
1. Multi-floor route from `A1_LOBBY` (or `HUB_A_LOBBY`) to `B_B_L2_AI_LAB_1` (Aras 2) in `STAIRS` mode picks a Tier 1 stair (`RW_MID_WC_B` or `RW_SOUTH_TOILET`, NOT `HUB_A_LIFT`, `RW_J1`, or `RW_J4`).
2. Multi-floor route from `A1_CACT` to `B_D_L2_MM_2` (Aras 2) in `STAIRS` mode picks a Tier 1 stair (`LW_J6` or `LW_SOUTH_TOILET`, NOT `HUB_A_LIFT`, `LW_J1`, or `LW_J3`).
3. Multi-floor route in `LIFT` mode still uses `HUB_A_LIFT`.

- [ ] **Step 2: Run test to verify it fails**

Run: `node scripts/verify_stair_priority.js`
Expected: FAIL because `calculateFullRoute` currently picks `HUB_A_LIFT` / `RW_J1` / `LW_J1` (Tier 2).

- [ ] **Step 3: Update `STAIRWAY_NODES` with `tier: 1 | 2` and update `calculateFullRoute(room)`**

In `ftmk_map.html`, tag each entry in `STAIRWAY_NODES` with `tier: 1` (Blue-tier: `RW_MID_WC_B`, `RW_SOUTH_TOILET`, `E1_CORRIDOR_2`, `E1_LR1_DOOR`, `LW_J6`, `LW_SOUTH_TOILET`) or `tier: 2` (Red-tier: `HUB_A_LIFT`, `RW_J1`, `RW_J3`, `RW_J4`, `LW_J1`, `LW_J3`, `LW_J4`). In `calculateFullRoute(room)`, evaluate Tier 1 stairs first; only evaluate Tier 2 stairs if no Tier 1 stair yields a valid two-leg path.

- [ ] **Step 4: Run test to verify it passes**

Run: `node scripts/verify_stair_priority.js`
Expected: PASS (exit code 0).

- [ ] **Step 5: Commit**

```bash
git add app/src/main/assets/ftmk_map.html scripts/verify_stair_priority.js
git commit -m "feat: prioritize mid/south wing stairs (Tier 1) over entrance stairs (Tier 2)"
```

---

### Task 3: Visible 3D Staircases, Stairs Filter Chip, and UI Polish

**Files:**
- Modify: `app/src/main/assets/ftmk_map.html` (`categoryChips`, `buildFacilityRecords`, 3D block styling for `Stairs`)
- Test: `scripts/verify_stair_visibility.js`

**Interfaces:**
- Consumes: `STAIR_SPECS`, `pushGeneratedFacility(opts)`, `renderMap()`, `applyCategoryFilter()`.
- Produces: Visible 3D extruded `Stairs` blocks (`extrude3D: true`, distinct amber/indigo stair color palette, `ic: "🪜"`, `searchable: true`), `🪜 Stairs` chip in `#categoryChips`, and polished 3D contrast/label legibility.

- [ ] **Step 1: Write the failing stair visibility test**

Create `scripts/verify_stair_visibility.js` asserting:
1. `ftmk_map.html` `#categoryChips` includes a button with `data-cat="Stairs"`.
2. In `buildFacilityRecords()`, `STAIR_SPECS` calls `pushGeneratedFacility` with `extrude3D: true` (not `false`), adding Stair 3D blocks to `COMPACT_BLOCKS` and `FTMK_ROOMS` for Aras 1–4.
3. No `Stairs` block is relegated to `pathOnlyFacilities`.

- [ ] **Step 2: Run test to verify it fails**

Run: `node scripts/verify_stair_visibility.js`
Expected: FAIL because `STAIR_SPECS` currently passes `extrude3D: false` and `#categoryChips` has no `Stairs` button.

- [ ] **Step 3: Enable 3D extrusion & directory visibility for Stairs, add `🪜 Stairs` chip, and polish 3D visuals**

Update `buildFacilityRecords()` so `STAIR_SPECS` renders 3D extruded blocks (`extrude3D: true`, distinct stair roof/wall colors, `extH: 2.6`, `ic: "🪜"`), add `<button class="cat-chip ..." data-cat="Stairs">🪜 Stairs</button>` to `#categoryChips`, and refine 3D slab/room shadow contrast and button active states for crisp mobile legibility.

- [ ] **Step 4: Run test to verify it passes**

Run: `node scripts/verify_stair_visibility.js`
Expected: PASS (exit code 0).

- [ ] **Step 5: Commit**

```bash
git add app/src/main/assets/ftmk_map.html scripts/verify_stair_visibility.js
git commit -m "feat: render visible 3D staircase blocks and add Stairs filter chip"
```

---

### Task 4: Floor-by-Floor Exact Plan Alignment (Aras 1–4 Rooms, Stairs, Toilets) & GeoJSON Sync

**Files:**
- Modify: `app/src/main/assets/ftmk_map.html` (`TOILET_SPECS`, `STAIR_SPECS`, `ROOMS_DATA` / floor-specific room polygons across Aras 1–4)
- Modify: `app/src/main/assets/ftmk_map.geojson`
- Test: `scripts/verify_geojson_parity.js`

**Interfaces:**
- Consumes: 4-page FTMK Aras 1–4 directory PDF + 4 architectural CAD floor-plan images (`Ground Floor` = Aras 1, `1st Floor` = Aras 2, `2nd Floor` = Aras 3, `3rd Floor` = Aras 4).
- Produces: Floor-accurate room, stair, and toilet coordinates/polygons in `ftmk_map.html` and synchronized `ftmk_map.geojson`.

- [ ] **Step 1: Write the failing GeoJSON & floor-plan parity test**

Create `scripts/verify_geojson_parity.js` asserting:
1. `ftmk_map.geojson` is valid JSON `FeatureCollection` with features across floors 1–4.
2. Every `Stairs` and `Toilets` entry in `ftmk_map.html` has a matching feature in `ftmk_map.geojson` with identical `floor`, `category`, and coordinates (within `0.001` tolerance).
3. Room names (`name`) are preserved and Aras 4 Block D/E footprints reflect the 3rd Floor CAD layout.

- [ ] **Step 2: Audit and update `TOILET_SPECS`, `STAIR_SPECS`, and Aras 1–4 room polygons in `ftmk_map.html`**

Review each floor (Aras 1 / Ground, Aras 2 / 1st, Aras 3 / 2nd, Aras 4 / 3rd) against the 4 CAD images and 4-page PDF:
- Verify exact `(cx, cy, w, hp, ang)` of every toilet and staircase without shifting them.
- Update room footprints per floor (including upper-wing office/cubicle blocks and Aras 4 Block D/E hall/lab shapes) while keeping all existing room names.

- [ ] **Step 3: Regenerate/update `ftmk_map.geojson` to match `ftmk_map.html` 100%**

Sync all GeoJSON `Feature` polygons, properties, and summary counts in `ftmk_map.geojson` (and update `#geoJsonSummaryText` in `ftmk_map.html`).

- [ ] **Step 4: Run all verification scripts and Android Gradle build**

Run:
- `node scripts/verify_ftmk_map_android6.js`
- `node scripts/verify_stair_priority.js`
- `node scripts/verify_stair_visibility.js`
- `node scripts/verify_geojson_parity.js`
- `.\gradlew.bat assembleUserDebug`
Expected: All 4 Node verification scripts PASS and Gradle `assembleUserDebug` succeeds with exit code 0.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/assets/ftmk_map.html app/src/main/assets/ftmk_map.geojson scripts/verify_geojson_parity.js
git commit -m "feat: align Aras 1-4 room, stair, and toilet 3D footprints to floor plans"
```
