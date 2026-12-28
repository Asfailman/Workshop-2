# QR Code 3D Map Sharing (30-Minute Web Link) — Design

**Date:** 2026-12-24  
**Status:** Draft (awaiting approval)

## Intent & Why

When a visitor asks the campus robot for directions, they should be able to view the 3D interactive map on the robot **and** take that exact route with them on their own device (Android, iOS, Mac, tablet — any modern browser) by scanning a QR code. For basic safety and tidiness, the shared link should expire after **30 minutes** so visitors only have a temporary viewing window after scanning.

## Goals

- Add a **QR Code** button right next to "Open 3D Interactive Map" on direction chat responses **and** inside the `InteractiveMapActivity` 3D map screen.
- Tapping the button opens a clean popup dialog displaying a QR code encoding a public HTTPS URL with the current route (`start`, `dest`) and an expiry timestamp (`exp` = now + 30 minutes), plus a clear `"Expires in 30 min"` label and close button.
- Visitors can scan the QR code over **their own mobile data** from any device without installing an app or seeing a tunnel warning page.
- Opening the link loads the same FTMK 3D interactive map with the route pre-loaded (`navigateBetweenFacilities` / `navigateToFacilityByName`), a live countdown badge showing remaining time, and mobile-friendly touch controls.
- After 30 minutes (`Date.now() >= exp`), the web page clears/hides the map, displays a **"Link Expired — Please ask the robot for a new QR code"** screen, and attempts `window.close()`.
- Keep a **single source of truth** for the 3D map HTML/GeoJSON (`app/src/main/assets/ftmk_map.html`) so updates to the robot's map automatically reflect on the hosted website.

## Non-Goals

- High-security / tamper-proof server-side token revocation (explicitly not needed; client-side expiry check is acceptable).
- Live robot control, patrol, or teleop buttons on the public web page (those stay inside the Android app only).
- Requiring the FastAPI backend PC or ngrok to be online for visitors to open the 3D map.

## Anti-Goals

- Breaking the existing Android WebView `InteractiveMapActivity` experience (when no query parameters are present, `ftmk_map.html` must behave exactly as before with no expiry banner or overlay).
- Requiring camera permissions or a heavy SDK just to render a QR code on Android.

## Constraints

- Android `minSdk = 23`, Kotlin, existing dependencies (`app/build.gradle.kts`).
- The public base URL must be configurable via `gradle.properties` (`publicMapUrl` -> `BuildConfig.PUBLIC_MAP_URL`) so the owner can plug in their GitHub Pages URL without editing Kotlin code.
- Mobile browsers generally ignore `window.close()` for tabs opened directly from a QR scan, so clearing the map and showing an expired blocking screen is the reliable enforcement mechanism.

## Approaches Considered

| Approach | Summary | Trade-offs | Decision |
| --- | --- | --- | --- |
| **A. FastAPI backend + ngrok** | Add `POST /api/v1/map-share` and serve `/map/{token}` from the existing backend behind ngrok. | True server-side 30-min invalidation and no new hosting account, **but** requires backend PC + ngrok to stay running and ngrok free tier shows a one-time "Visit Site" warning page on phones. | Rejected |
| **B. GitHub Pages static hosting** | Publish `ftmk_map.html` via GitHub Pages; encode `start`, `dest`, and `exp` (epoch ms) in the URL query string. | Easy setup/deploy, fast on mobile data, no warning page, works even if backend is off; **but** expiry is client-side only (acceptable per user). | **Selected** |
| **C. FastAPI backend + Cloudflare Tunnel** | Same as Approach A, replacing ngrok with Cloudflare Tunnel. | Removes ngrok warning while keeping server-side expiry, **but** adds extra tunnel setup/maintenance. | Rejected |

## Design Details

### 1. Public Web Map (`app/src/main/assets/ftmk_map.html`)
Add a small, self-contained `<script>` block that activates **only** when URL query parameters contain `exp` (or `start`/`dest`):
- Parses `start`, `dest`, and `exp` (Unix timestamp in milliseconds) from `window.location.search`.
- **If `exp` is present:**
  - If `Date.now() >= exp` (or `exp` is invalid/NaN), immediately hide `#mapViewport` / main map UI (do not render the route) and show a full-screen **"Link Expired"** overlay with a message asking the user to scan a new QR code from the robot. Call `window.close()` as a best-effort attempt.
  - Otherwise, show a compact floating countdown badge (e.g., `Expires in 29:59`) updating every second. When it hits `00:00`, trigger the same expired state + `window.close()` attempt.
  - Also re-check `Date.now() >= exp` on `visibilitychange` so if the user locks their phone and re-opens the tab after 30 minutes, it expires immediately.
- **Route pre-loading:**
  - When the map finishes initializing, if both `start` and `dest` are present, call `window.navigateBetweenFacilities(start, dest)`. If only `dest` is present, call `window.navigateToFacilityByName(dest)`.
- **Android WebView safety:** When opened as `file:///android_asset/ftmk_map.html` with no `exp` parameter, nothing in the expiry UI renders and behavior is unchanged.

### 2. GitHub Pages Deployment (`.github/workflows/deploy-map-pages.yml`)
- Add a GitHub Actions workflow triggered on pushes to `main` touching `app/src/main/assets/ftmk_map.html` or `app/src/main/assets/ftmk_map.geojson` (plus `workflow_dispatch`).
- Copies `app/src/main/assets/ftmk_map.html` to `_site/index.html` and `app/src/main/assets/ftmk_map.geojson` to `_site/ftmk_map.geojson`, then deploys `_site/` using `actions/upload-pages-artifact` + `actions/deploy-pages`.
- Document the one-time GitHub repo setting (**Settings → Pages → Source: GitHub Actions**) and setting `publicMapUrl` in `gradle.properties`.

### 3. Android QR Generation & UI
- Add `com.google.zxing:core:3.5.3` (pure Java, tiny, works offline) to `app/build.gradle.kts`.
- Add `PUBLIC_MAP_URL` `buildConfigField` in `app/build.gradle.kts` driven by `gradleProperty("publicMapUrl")`, defaulting to a placeholder GitHub Pages URL (e.g. `https://<username>.github.io/<repo>/`) clearly commented so the user can plug in their real URL.
- Create a small helper `MapShareQrHelper.kt`:
  - `buildShareUrl(baseUrl, startName, destinationName, ttlMinutes = 30)`: safely URL-encodes `start` (optional), `dest` (optional), and `exp = System.currentTimeMillis() + 30 * 60 * 1000L`.
  - `generateQrBitmap(content, sizePx = 512)`: generates a crisp black-on-white `Bitmap` using ZXing `QRCodeWriter`.
  - `showQrDialog(context, startName, destinationName)`: inflates a clean `dialog_qr_map.xml` showing the route title, QR image, `"Valid for 30 minutes on any device (Android, iOS, Mac, Tablet)"` hint, expiry wall-clock time (e.g., `"Expires at 02:30 AM"`), and a `"Close"` button.
- **Entry Point 1 — Direction Reply (`item_chat_ai.xml` / `ChatAdapter.kt`):**
  - Place a `"📱 QR Code"` button side-by-side with `btnViewMap` (`"🗺️ Open 3D Interactive Map"`), visible whenever `message.roomId != null`. Clicking it calls `MapShareQrHelper.showQrDialog(context, message.startRoomName, message.roomName)`.
- **Entry Point 2 — 3D Map Screen (`activity_interactive_map.xml` / `InteractiveMapActivity.kt`):**
  - Add a compact `"QR"` button at the top bar next to the idle timer / back button. Clicking it calls `MapShareQrHelper.showQrDialog(this, intent.getStringExtra("START_NAME"), intent.getStringExtra("DESTINATION_NAME"))`.

## Verification Plan

- **Unit tests (JVM):** Test `MapShareQrHelper.buildShareUrl` for encoding special characters, optional `start`, exact 30-minute `exp` offset, and handling trailing slashes on `baseUrl`.
- **Browser / JS verification:** Open `ftmk_map.html` locally with:
  1. Valid future `exp` + `start` + `dest` → route loads and countdown ticks down.
  2. Past `exp` → map is hidden and expired overlay displays immediately.
  3. No query params → Android WebView behavior unchanged (no countdown badge, no overlay).
- **Android build:** Run Gradle compile/unit tests (`./gradlew :app:testUserDebugUnitTest`) to verify ZXing, layouts, and Kotlin code build cleanly.

## Left to the Builder

- Exact visual styling/icons for `dialog_qr_map.xml` and the QR button (match existing dark/sky-blue `#0F172A` / `#1987B8` theme).
- Exact placement of the countdown badge in `ftmk_map.html` so it doesn't overlap the floor switcher or stair transition banner on narrow mobile screens.
