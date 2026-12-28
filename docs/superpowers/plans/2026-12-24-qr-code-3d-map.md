# QR Code 3D Map Sharing (30-Minute Web Link) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a QR Code share button on direction replies and inside the 3D interactive map screen that opens a popup QR code linking to a GitHub Pages-hosted copy of `ftmk_map.html` with the route pre-loaded and a 30-minute client-side expiry timer.

**Architecture:** Single source of truth — `app/src/main/assets/ftmk_map.html` gains a self-contained URL-parameter & 30-minute expiry controller that activates only when query parameters (`exp`, `start`, or `dest`) are present, leaving the Android WebView untouched. A GitHub Actions workflow publishes `ftmk_map.html` (as `index.html`) and `ftmk_map.geojson` to GitHub Pages. On Android, `MapShareQrHelper` builds the expiring URL from `BuildConfig.PUBLIC_MAP_URL` (driven by `gradle.properties`), renders an offline QR `Bitmap` with ZXing `core`, and shows `dialog_qr_map.xml` from both `ChatAdapter` and `InteractiveMapActivity`.

**Tech Stack:** Kotlin (Android `minSdk = 23`), ZXing `com.google.zxing:core:3.5.3`, HTML/JS (`ftmk_map.html`), GitHub Actions + GitHub Pages, JUnit 4, Node.js (verification script).

**Spec:** [2026-12-24-qr-code-3d-map-design.md](../specs/2026-12-24-qr-code-3d-map-design.md)

## Global Constraints

- `minSdk = 23`, Kotlin, JVM target `11` (`app/build.gradle.kts`).
- No camera permissions or heavy SDKs — use pure-Java `com.google.zxing:core:3.5.3`.
- `PUBLIC_MAP_URL` must be configurable via `gradleProperty("publicMapUrl")` in `gradle.properties`, defaulting to a clearly commented placeholder GitHub Pages URL.
- Android WebView behavior when opening `file:///android_asset/ftmk_map.html` with no query parameters must remain completely unchanged (no countdown badge, no expiry overlay).
- Default link lifetime is exactly **30 minutes** (`30 * 60 * 1000L` ms).
- Do not modify or add live robot control / patrol / teleop buttons on the public web page.

## Review Focus

- **Malformed or non-numeric `exp` query parameter** (e.g. `?exp=abc`, `?exp=-1`, `?exp=0`): web page should treat it as expired and show the blocking "Link Expired" overlay instead of `NaN:NaN` or staying unlocked forever.
- **Device wakes up after 30 minutes** (user locks phone / backgrounds tab): `visibilitychange` handler must immediately re-check `Date.now() >= exp` and lock the view instead of waiting for the next timer tick.
- **Base URL formatting in `gradle.properties`** (trailing slash, missing trailing slash, whitespace, or already having `?` query string): `buildShareUrl` must produce a clean, valid URL without double slashes or broken query separators.
- **Room names with spaces, slashes, `&`, or Unicode** (e.g. `"AI Lab 1"`, `"B/L2 & Hall"`): must be properly percent-encoded in the query string and decoded cleanly when `ftmk_map.html` reads them.
- **QR dialog opened when `startName` is null/blank or `destinationName` is null/blank**: omit empty params from the URL cleanly (never pass `start=null` or `dest=`).

---

### Task 1: Add URL-Param Route Loading & 30-Minute Expiry to `ftmk_map.html`

**Files:**
- Modify: `app/src/main/assets/ftmk_map.html` (add expiry overlay markup + CSS + self-contained script right before `</body>`)
- Create: `scripts/verify_qr_share_expiry.js` (automated Node.js check for query parsing, expiry logic, and clean no-param behavior)

**Interfaces:**
- Consumes: URL query parameters `?start=<encoded>&dest=<encoded>&exp=<epoch_ms>`
- Consumes existing functions: `window.navigateBetweenFacilities(start, dest)` and `window.navigateToFacilityByName(dest)`
- Produces: `#qrShareCountdown` floating badge (shown only when valid future `exp` is present), `#qrShareExpiredOverlay` blocking screen (shown when `exp` is missing-invalid/past or hits `00:00`), and `window.__QR_SHARE_STATE__` helper hook for testability.

- [ ] **Step 1: Write verification script `scripts/verify_qr_share_expiry.js`**

Checks the pure expiry/URL-parsing helper extracted inside a testable script or regex-loaded from `ftmk_map.html`:
- No query params (`""`) → `{ active: false, expired: false }`
- Future `exp` + `start=Main%20Entrance&dest=AI%20Lab%201` → `{ active: true, expired: false, start: "Main Entrance", dest: "AI Lab 1", remainingMs > 0 }`
- Past `exp` → `{ active: true, expired: true }`
- Non-numeric `exp=abc`, `exp=0`, `exp=-5` → `{ active: true, expired: true }`
- Format remaining milliseconds: `1799000` → `"29:59"`, `0` → `"00:00"`, `-1000` → `"00:00"`

- [ ] **Step 2: Run verification script to confirm it fails**

Run: `node scripts/verify_qr_share_expiry.js`
Expected: FAIL (expiry helper not yet present in `ftmk_map.html`)

- [ ] **Step 3: Implement the self-contained QR share controller in `app/src/main/assets/ftmk_map.html`**

Add minimal CSS + DOM elements (`#qrShareCountdown` pill and `#qrShareExpiredOverlay` full-screen card, both hidden by default) and a self-contained `<script>` block before `</body>` that:
- Defines `window.parseQrShareParams(search, nowMs)` and `window.formatQrRemaining(remainingMs)`.
- Runs on load:
  - If `active === false`: does nothing (Android WebView unchanged).
  - If `start` & `dest` are present, sets `window.__PENDING_NAV_PAIR = { start, dest }` (and invokes `window.navigateBetweenFacilities(start, dest)` if already loaded); else if only `dest` is present, sets `window.__PENDING_NAV_QUERY = dest`.
  - If `expired === true`: immediately shows `#qrShareExpiredOverlay` ("Link Expired — Please ask the robot for a new QR code"), hides `#mapViewport` (or clears route/map visibility), and calls `try { window.close(); } catch (e) {}`.
  - Otherwise: displays `#qrShareCountdown` (e.g. `Expires in 29:59`), ticks every 1000 ms, and re-checks on `document.visibilitychange`. When `Date.now() >= exp`, clears interval, hides badge, shows `#qrShareExpiredOverlay`, hides map, and attempts `window.close()`.
- Keep countdown badge positioned cleanly away from the floor switcher and `#stairTransitionBanner` on narrow mobile screens (e.g. bottom-center or bottom-right safe pill).

- [ ] **Step 4: Run verification script to confirm it passes**

Run: `node scripts/verify_qr_share_expiry.js`
Expected: PASS (all assertions pass)

- [ ] **Step 5: Commit**

```bash
git add app/src/main/assets/ftmk_map.html scripts/verify_qr_share_expiry.js
git commit -m "feat(map): support URL route params and 30-minute expiry overlay"
```

---

### Task 2: GitHub Pages Deployment Workflow

**Files:**
- Create: `.github/workflows/deploy-map-pages.yml`
- Modify: `README.md` (add short "Public 3D Map (GitHub Pages)" setup section documenting Pages source setting + `publicMapUrl` in `gradle.properties`)

**Interfaces:**
- Consumes: `app/src/main/assets/ftmk_map.html` and `app/src/main/assets/ftmk_map.geojson`
- Produces: GitHub Pages artifact `_site/index.html` and `_site/ftmk_map.geojson` deployed via `actions/upload-pages-artifact` and `actions/deploy-pages`.

- [ ] **Step 1: Create `.github/workflows/deploy-map-pages.yml`**

Workflow triggers on `push` to `main` touching `app/src/main/assets/ftmk_map.html`, `app/src/main/assets/ftmk_map.geojson`, or the workflow file itself, plus `workflow_dispatch`. Uses `permissions: contents: read, pages: write, id-token: write`, copies both asset files into `_site/` (renaming `ftmk_map.html` to `index.html`), uploads `_site/`, and deploys to the `github-pages` environment.

- [ ] **Step 2: Add setup instructions to `README.md`**

Briefly document the two one-time steps:
1. GitHub repo **Settings → Pages → Source: GitHub Actions**.
2. Set `publicMapUrl=https://<username>.github.io/<repo>/` in `gradle.properties` and rebuild the Android app.

- [ ] **Step 3: Validate YAML syntax**

Run: `python -c "import yaml; yaml.safe_load(open('.github/workflows/deploy-map-pages.yml')); print('YAML OK')"`
Expected: `YAML OK`

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/deploy-map-pages.yml README.md
git commit -m "ci: add GitHub Pages workflow for public 3D map"
```

---

### Task 3: Add ZXing Dependency, `PUBLIC_MAP_URL`, and `MapShareQrHelper`

**Files:**
- Modify: `app/build.gradle.kts` (add `PUBLIC_MAP_URL` `buildConfigField` + `com.google.zxing:core:3.5.3`)
- Create: `app/src/main/java/com/example/aiguidance_bot/utils/MapShareQrHelper.kt`
- Create: `app/src/main/res/layout/dialog_qr_map.xml`
- Test: `app/src/test/java/com/example/aiguidance_bot/utils/MapShareQrHelperTest.kt`

**Interfaces:**
- Produces:
  - `BuildConfig.PUBLIC_MAP_URL: String`
  - `MapShareQrHelper.DEFAULT_TTL_MINUTES = 30`
  - `MapShareQrHelper.buildShareUrl(baseUrl: String, startName: String?, destinationName: String?, nowMillis: Long = System.currentTimeMillis(), ttlMinutes: Int = DEFAULT_TTL_MINUTES): String`
  - `MapShareQrHelper.formatExpiryTime(expiryMillis: Long, locale: Locale = Locale.getDefault()): String`
  - `MapShareQrHelper.generateQrBitmap(content: String, sizePx: Int = 512): Bitmap`
  - `MapShareQrHelper.showQrDialog(context: Context, startName: String?, destinationName: String?)`

- [ ] **Step 1: Write unit tests in `MapShareQrHelperTest.kt`**

Test:
- `buildShareUrl_encodesStartDestAnd30MinExpiry` (checks URL encoding for spaces, `&`, `/` and exact `exp = now + 1_800_000L`)
- `buildShareUrl_omitsBlankOrNullStartAndDest` (checks no `start=null`, no `dest=`)
- `buildShareUrl_normalizesBaseUrlTrailingSlashAndWhitespace` (both with and without trailing `/`, leading/trailing spaces)
- `buildShareUrl_appendsWithAmpersandWhenBaseHasQuery` (if `baseUrl` already has `?foo=bar`)
- `buildShareUrl_fallsBackToPlaceholderWhenBaseUrlBlank` (Wait: better to guard/throw or assert valid URL; let's assert `require(baseUrl.isNotBlank())` throws `IllegalArgumentException`)

- [ ] **Step 2: Run unit tests to verify they fail**

Run: `.\gradlew.bat :app:testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.MapShareQrHelperTest"`
Expected: FAIL (`MapShareQrHelper` not found)

- [ ] **Step 3: Update `app/build.gradle.kts`**

Add inside `defaultConfig`:
```kotlin
buildConfigField(
    "String",
    "PUBLIC_MAP_URL",
    quotedProperty("publicMapUrl", "https://username.github.io/Workshop-2/")
)
```
Add inside `dependencies`:
```kotlin
implementation("com.google.zxing:core:3.5.3")
```

- [ ] **Step 4: Create `dialog_qr_map.xml` and `MapShareQrHelper.kt`**

- `dialog_qr_map.xml`: dark/sky-blue Material card matching existing theme (`#0F172A` / `#1E293B` / `#1987B8`) containing:
  - Route title (`tvQrRouteTitle`)
  - Crisp white rounded container holding `ivQrCode` (`240dp x 240dp`)
  - Expiry badge (`tvQrExpiry`, e.g., `"Expires at 02:30 AM (30 min)"`)
  - Hint text (`"Scan on any device (Android, iOS, Mac, Tablet)"`)
  - Close button (`btnCloseQrDialog`)
- `MapShareQrHelper.kt`:
  - `buildShareUrl(...)` using `java.net.URLEncoder.encode(value, "UTF-8")` (replacing `+` with `%20` for clean URLs).
  - `generateQrBitmap(content, sizePx)` using `QRCodeWriter().encode(...)` -> `Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)`.
  - `showQrDialog(context, startName, destinationName)` creates an `AlertDialog`, populates `dialog_qr_map.xml`, resets `ConversationIdleManager` on dismiss/click, and calls `show()`.

- [ ] **Step 5: Run unit tests to verify they pass**

Run: `.\gradlew.bat :app:testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.MapShareQrHelperTest"`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add app/build.gradle.kts app/src/main/java/com/example/aiguidance_bot/utils/MapShareQrHelper.kt app/src/main/res/layout/dialog_qr_map.xml app/src/test/java/com/example/aiguidance_bot/utils/MapShareQrHelperTest.kt
git commit -m "feat(android): add MapShareQrHelper with ZXing QR generation and 30m URL builder"
```

---

### Task 4: Wire QR Code Button into Chat Direction Replies & 3D Map Screen

**Files:**
- Modify: `app/src/main/res/layout/item_chat_ai.xml` (place `btnQrMap` side-by-side with `btnViewMap` in a horizontal `LinearLayout`)
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/ChatAdapter.kt` (bind `btnQrMap` visibility and click -> `MapShareQrHelper.showQrDialog`)
- Modify: `app/src/main/res/layout/activity_interactive_map.xml` (add compact floating `btnMapQr` button near top bar)
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/InteractiveMapActivity.kt` (wire `btnMapQr` click -> `MapShareQrHelper.showQrDialog`)

**Interfaces:**
- Consumes: `MapShareQrHelper.showQrDialog(context: Context, startName: String?, destinationName: String?)`
- Produces: Working QR button on every direction reply (`message.roomId != null`) and inside `InteractiveMapActivity`.

- [ ] **Step 1: Update `item_chat_ai.xml` and `ChatAdapter.kt`**

Wrap `btnViewMap` in a horizontal `LinearLayout` (`llMapActions`, `visibility="gone"` by default, toggled visible when `message.roomId != null`) containing:
- `btnViewMap` (`layout_weight="1"`, text `"🗺️ Open 3D Map"`)
- `btnQrMap` (`wrap_content`, marginStart `8dp`, backgroundTint `#1987B8`, text `"📱 QR"`)
In `ChatAdapter.kt`, clear listeners when hidden, and when `message.roomId != null`, wire `btnQrMap` to `MapShareQrHelper.showQrDialog(itemView.context, message.startRoomName, message.roomName)`.

- [ ] **Step 2: Update `activity_interactive_map.xml` and `InteractiveMapActivity.kt`**

Add a compact floating `Button` (`btnMapQr`, text `"📱 QR"`, styled dark/sky-blue with `elevation="8dp"`) anchored to top-end (or beside `btnBack` so it never collides with `cardIdleTimer`).
In `InteractiveMapActivity.kt`, wire `btnMapQr.setOnClickListener` to:
```kotlin
MapShareQrHelper.showQrDialog(
    context = this,
    startName = intent.getStringExtra("START_NAME"),
    destinationName = intent.getStringExtra("DESTINATION_NAME")
)
```

- [ ] **Step 3: Build & run unit tests**

Run: `.\gradlew.bat :app:testUserDebugUnitTest`
Expected: BUILD SUCCESSFUL, all unit tests pass.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/res/layout/item_chat_ai.xml app/src/main/java/com/example/aiguidance_bot/ui/ChatAdapter.kt app/src/main/res/layout/activity_interactive_map.xml app/src/main/java/com/example/aiguidance_bot/ui/InteractiveMapActivity.kt
git commit -m "feat(ui): add QR share button to direction replies and 3D map screen"
```
