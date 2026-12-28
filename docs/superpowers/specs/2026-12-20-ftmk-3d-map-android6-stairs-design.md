# FTMK 3D Map: Android 6 UI Fix, Stair Priority & Visibility, and Exact Plan Alignment

**Date:** 2026-12-20  
**Approach:** Approach 1 — Self-Contained 3D Map Fix + Exact Plan Sync

## 1. Intent & Why
- **Fix Android 6 (API 23) disappearing buttons:** Users running the app on Android 6 devices see buttons inside the 3D map (`ftmk_map.html`) disappear or fail to render.
- **Prioritize front/wing stairs over main-entrance stairs:** Multi-floor routes should prefer staircases located in front / along the wings rather than routing through the main-entrance lobby stairs (`HUB_A_LIFT`).
- **Make stairs visible on the 3D map:** Users should be able to see where every staircase is located directly on the map, not just as an invisible routing waypoint.
- **Exact floor plan fidelity:** All staircase and toilet positions across Aras 1–4 must match the official FTMK Aras 1–4 floor plan PDFs exactly, without shifting or adjusting their locations, alongside general UI/3D polish.

## 2. Goals, Non-Goals, and Anti-Goals
- **Goals:**
  - Every button, control stack, category chip, floor switcher, and modal in `ftmk_map.html` renders and responds reliably offline on Android 6 (API 23) WebView.
  - Multi-floor stair routing prioritizes wing/front staircases over the main-entrance staircase (`HUB_A_LIFT`).
  - Staircases are rendered visibly on the 3D map (3D extruded block/stepped marker + `🪜` label/icon) at their exact floor plan coordinates.
  - Every stair and toilet coordinate across Aras 1–4 in `ftmk_map.html` and `ftmk_map.geojson` matches the provided 4-page FTMK floor plan PDFs.
  - Native layout attributes in `activity_interactive_map.xml` (and other map layouts if affected) are compatible with API 23.
- **Non-Goals:**
  - Rewriting the 3D map into native Android views (Approach 2 was rejected).
  - Changing the robot telemetry bridge (`AndroidBridge`), backend APIs, or room/lab locations unrelated to stairs, toilets, and Android 6 UI.
- **Anti-Goals:**
  - Relying on external CDNs (like `cdn.tailwindcss.com`) that fail offline or on older Android 6 WebViews.
  - Moving or "snapping" stairs/toilets away from their exact positions on the official FTMK floor plan PDFs.

## 3. Constraints
- `minSdk = 23` (Android 6.0 Marshmallow) in `app/build.gradle.kts`.
- `ftmk_map.html` must work completely offline inside Android `WebView` (`file:///android_asset/ftmk_map.html`).
- Stair and toilet locations must match the 4-page FTMK Aras 1–4 PDF plans exactly (no manual shifting).

## 4. Approaches Considered
1. **Approach 1: Self-Contained 3D Map Fix + Exact Plan Sync (Selected)**
   - Replace the external Tailwind CDN in `ftmk_map.html` with inline, Android 6–compatible CSS and audit JS for API 23 WebView compatibility; update stair priority, stair 3D rendering, and exact stair/toilet coordinates in `ftmk_map.html` + `ftmk_map.geojson`.
   - *Trade-off:* Keeps the entire 3D map self-contained in `ftmk_map.html`, works offline on Android 6+, and preserves desktop browser previewing.
2. **Approach 2: Move Map Buttons to Native Android XML**
   - Move floating buttons into `activity_interactive_map.xml` and bridge them via `evaluateJavascript`.
   - *Trade-off:* Splits UI state across Kotlin and JS and breaks standalone HTML map previewing.

## 5. Design Details

### 5.1 Android 6 (API 23) WebView UI Fix
- **Remove external Tailwind CDN:** Remove `<script src="https://cdn.tailwindcss.com/3.4.17"></script>` (and external Google Fonts dependency fallback) from `ftmk_map.html`.
- **Inline Android 6–safe CSS:** Define explicit CSS rules for all layout, button, badge, chip, floating bar, control stack, bottom bar, and modal classes currently using Tailwind utilities.
  - Avoid CSS features unsupported or buggy on Android 6 WebView (Chrome 44–50): avoid `gap` on flex/grid (use margins instead), avoid `backdrop-filter` / `backdrop-blur` (use solid/semi-transparent `rgba(...)` backgrounds), avoid `inset: 0` shorthand where unsupported (use `top: 0; right: 0; bottom: 0; left: 0;`), and avoid CSS color-mix/modern Tailwind v3 `rgb(... / alpha)` syntax.
  - Ensure `button` elements have explicit `display`, `visibility`, `opacity`, `background`, `color`, `min-height`/`min-width`, and `z-index` so they never collapse to 0px or hide behind the WebView canvas.
- **JS compatibility audit (Our call):** Since the map itself loads on the user's Android 6 device while buttons disappear, target Chrome 50+ WebView compatibility: audit `ftmk_map.html` for ES2017+/ES2020+ syntax (`?.`, `??`, `Object.entries`/`values`, `Array.prototype.flat`, etc.) and replace or polyfill any syntax that could fail on Android 6 WebView.
- **Native XML check:** In `activity_interactive_map.xml`, replace API 26+ `android:paddingHorizontal` / `android:paddingVertical` with `android:paddingLeft`/`Right`/`Top`/`Bottom` (and check `activity_ftmk_map.xml` for the same).

### 5.2 Stair Priority Routing
- In `ftmk_map.html` (`calculateFullRoute(room)`):
  - When `state.routeMode === "STAIRS"` and the route spans multiple floors (`!sameFloor`), use a **two-tier stair priority**:
    1. **Tier 1 — Preferred Stairs (Blue-tier: mid-wing & south-end stairs, next to toilets/mid-corridors):**
       - Right Wing (Block B & C): `RW_MID_WC_B` (Block B Mid Toilet & Stairs), `RW_SOUTH_TOILET` (Block B South-End Toilet & Stairs), `E1_CORRIDOR_2` (Block C Mid Toilet & Stairs), `E1_LR1_DOOR` (Block C Lower/End Stairs).
       - Left Wing (Block D & E): `LW_J6` (Block D Mid Stairs), `LW_SOUTH_TOILET` (Left Wing South Toilet & Stairs).
       - Always pick the shortest valid path among Tier 1 stairs first.
    2. **Tier 2 — Fallback / Use-Less Stairs (Red-tier: upper-wing & main-entrance stairs):**
       - `HUB_A_LIFT` (Block A Lobby/Main Entrance), `RW_J1`, `RW_J3`, `RW_J4`, `LW_J1`, `LW_J3`, `LW_J4`.
       - Only used as a fallback if no Tier 1 stair has a valid path to both origin and destination.
  - When `state.routeMode === "LIFT"`, keep using `HUB_A_LIFT`.

### 5.3 Visible Staircases on the 3D Map & Polish
- **3D Stair Rendering:** Remove the restriction that skips 3D boxes for `Stairs`. Render staircases as distinct 3D extruded blocks (with a recognizable stair/amber-purple visual style and `🪜` badge/label) so users can immediately spot every staircase on each floor.
- **Selectable & Filterable Stairs (Our call):** Make staircases tappable/searchable and add a `🪜 Stairs` category filter chip alongside `🚻 Toilets`, matching how Toilets work so users can easily locate and highlight all staircases.
- **Visual Polish:** Refine 3D extrusion contrast, button spacing, active states, and label legibility on both mobile (Android 6) and larger tablet/robot screens.

### 5.4 Exact Plan Alignment (Aras 1–4)
- **Source of Truth:** Use both:
  1. The 4-page FTMK Aras 1–4 directory PDF (matching `FLOOR_IMAGES` in `ftmk_map.html`) for room names, labels, and stair/toilet assignments.
  2. The 4 architectural CAD floor-plan images (`Ground Floor` = Aras 1, `1st Floor` = Aras 2, `2nd Floor` = Aras 3, `3rd Floor` = Aras 4) for exact room, stair, toilet, and upper-wing block footprints.
- Cross-check every room, staircase, and toilet floor-by-floor in `ftmk_map.html` (`buildFacilityRecords`, `STAIRWAY_NODES`, `CORRIDOR_NODES`) and `ftmk_map.geojson`:
  - **Aras 1 (Ground Floor) – Aras 4 (3rd Floor):** Update 3D extruded room polygons, staircase blocks, and toilet blocks floor-by-floor to match the exact CAD footprints (including upper-wing office/cubicle rows, Block D/E Aras 4 large hall/lab shapes, and exact stair/toilet positions) while preserving all existing room names.
  - Do not shift or adjust stair and toilet positions away from their exact plan locations.
- Regenerate/update `ftmk_map.geojson` to stay 100% consistent with `ftmk_map.html`.

## 6. Left to the Builder (Implementation Plan)
- Exact CSS class-by-class conversion from Tailwind utilities to inline CSS rules in `ftmk_map.html`.
- Exact coordinate extraction/verification from the 4-page PDF floor plans into `ftmk_map.html` and `ftmk_map.geojson`.
- Building and testing the APK / WebView rendering on Android 6 (API 23) and verifying all buttons, stair routes, and exact marker positions.
