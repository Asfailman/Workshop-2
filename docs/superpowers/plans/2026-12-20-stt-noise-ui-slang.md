# Android 6 / Robot Speech-to-Text, Mic UI, and Bilingual Slang Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Improve noisy-environment voice capture on Android 6 / robot hardware, replace the small hold-only mic icon with a prominent Tap-to-Talk button + Cancel action, and improve English/Malay/slang STT accuracy.

**Architecture:** Upgrade the existing local pipeline across three coordinated layers: (1) Android `AudioRecord` hardware effects (`NoiseSuppressor`, `AutomaticGainControl`, `AcousticEchoCanceler`) + adaptive noise-floor calibration in `WavRecorder.kt` paired with a pure-NumPy 90Hz high-pass filter in `stt_service.py`; (2) a larger `54dp` circular Tap-to-Talk mic button and an explicit Cancel button in `cardVoiceOverlay` (`activity_main.xml` + `MainActivity.kt`); and (3) a bilingual Manglish `CAMPUS_INITIAL_PROMPT` passed on every Whisper pass, relaxed `ms`/`id` override, and expanded slang/acoustic-slip rules in `CampusSpeechCorrector.kt` and `AI/campus_nlp.py`.

**Tech Stack:** Kotlin (Android `minSdk = 23`, `targetSdk = 35`), Python 3 (`faster-whisper`, `pywhispercpp`, `numpy`, `pytest`/`unittest`), JUnit4, Gradle.

**Spec:** `docs/superpowers/specs/2026-12-20-stt-noise-ui-slang-design.md`

## Global Constraints
- Must run on Android 6.0 (`minSdk = 23`) through `targetSdk = 35`; all `android.media.audiofx.*` calls must check `isAvailable()` and fail safely if unsupported.
- Keep STT 100% local/offline-ready (no cloud STT APIs, no `noisereduce`/`rnnoise` dependencies, no new multi-GB model downloads).
- Keep `/api/v1/assistant/voice` and preview endpoints backward-compatible.
- Preserve soft word onsets (e.g., `"hello"`, `"how"`) and general English chitchat (e.g., `"how to be a good person"`, `"can you help me"`).
- Keep `"clear room"` / `"bilik clear"` mapped to **`Clear Room` (`Bilik CLeaR FTMK`, `B_D_L2_FTMK_CLEAR_ROOM`)** — never rewrite `"clear room"` to `"Bilik Kuliah"`.

## Review Focus
- **Loud steady robot/fan noise (>100 RMS) during initial 200ms:** `WavRecorder`'s adaptive noise-floor must clamp its baseline so ambient hum neither prevents `onSilenceDetected` from firing nor falsely blocks `hasSpeechDetected()`.
- **Low-frequency motor rumble (<90Hz) + quiet voice:** Backend high-pass filter in `_ensure_16k_mono_wav` must strip 50–80Hz rumble before RMS auto-gain so rumble does not starve speech gain.
- **Mixed Manglish (`"macam mana nak pergi ai lab"`):** `STTService.transcribe` must pass `CAMPUS_INITIAL_PROMPT` on the initial auto-detect pass and must not discard a valid `ms`/`id` mixed transcript for English gibberish.
- **Real `Clear Room` vs `"where its the clear room"`:** `CampusSpeechCorrector` and `CampusNLP` must normalize `"where its"` → `"where is"` while preserving `"clear room"` as `Clear Room`.
- **Unsupported `audiofx` on Android 6 / emulator:** `WavRecorder.startRecording` must still succeed and record cleanly if `NoiseSuppressor.create(...)` returns `null` or throws.

---

### Task 1: Backend Speech-Band High-Pass Filter & Bilingual Manglish Whisper Tuning

**Files:**
- Modify: `module_1_back_end/backend/services/stt_service.py:53-55,122-203,433-476`
- Test: `tests/test_stt_sensitivity.py`

**Interfaces:**
- Consumes: WAV audio bytes in `STTService.transcribe(...)` and `_ensure_16k_mono_wav(input_wav_path: str, output_wav_path: str) -> Tuple[str, float]`
- Produces:
  - `_apply_speech_highpass(audio_f64: np.ndarray, sample_rate: int = 16000, cutoff_hz: float = 90.0) -> np.ndarray`
  - Updated `CAMPUS_INITIAL_PROMPT` with bilingual English + Malay campus phrasing
  - Updated `_run_fw` invocation passing `CAMPUS_INITIAL_PROMPT` on auto-detect and relaxed `ms`/`id` fallback

- [ ] **Step 1: Write failing tests in `tests/test_stt_sensitivity.py`**

Add tests to `TestSttSensitivityAndSpeed` verifying:
1. `test_highpass_strips_low_freq_rumble_and_preserves_speech`: a 16kHz clip mixing 60Hz motor rumble (amplitude 4000) and 300Hz quiet speech (amplitude 250) processed through `_ensure_16k_mono_wav` reduces 60Hz energy by >75% while boosting speech RMS above `1200.0`.
2. `test_bilingual_prompt_and_auto_detect_pass`: assert `CAMPUS_INITIAL_PROMPT` contains both English and Malay campus cues (`"AI Lab"`, `"Bilik Kuliah"`, `"Macam mana nak pergi"`), and mock `STTService._fw_gpu_model` to verify `transcribe(..., language="auto")` passes `initial_prompt=CAMPUS_INITIAL_PROMPT` on the first pass and preserves a `ms` transcript like `"macam mana nak pergi ai lab"` when `language_probability >= 0.70` and `avg_logprob >= -0.95`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_stt_sensitivity.py -v`
Expected: FAIL on the two new tests (60Hz rumble dominates auto-gain; `initial_prompt` is `None` on auto-detect).

- [ ] **Step 3: Implement `_apply_speech_highpass`, bilingual `CAMPUS_INITIAL_PROMPT`, and relaxed `ms`/`id` fallback in `module_1_back_end/backend/services/stt_service.py`**

1. Add `_apply_speech_highpass(audio_f64: np.ndarray, sample_rate: int = 16000, cutoff_hz: float = 90.0) -> np.ndarray` using a 1st-order RC high-pass filter (`alpha = rc / (rc + dt)` where `rc = 1 / (2 * pi * cutoff_hz)`, `dt = 1 / sample_rate`) and call it inside `_ensure_16k_mono_wav` right after resampling to 16kHz (before silence trimming and RMS auto-gain).
2. Update `CAMPUS_INITIAL_PROMPT`:
   `"Show me where is AI Lab, Programming Lab, Bilik Kuliah, Dewan Kuliah, Clear Room, C-ACT, library, toilet. Macam mana nak pergi, dekat mana, tolong tunjukkan."`
3. In `STTService.transcribe`:
   - Pass `CAMPUS_INITIAL_PROMPT` on the primary pass even when `fw_lang is None` (`_run_fw(fw_lang, CAMPUS_INITIAL_PROMPT, use_vad=True)`), and use `beam_size=2`.
   - Relax the non-`en` override: only re-run `"en"` when `info.language not in ("ms", "id")` OR `info.language_probability < 0.70` OR `auto_lp < -0.95`.
   - Also pass `initial_prompt=CAMPUS_INITIAL_PROMPT` on the `whisper.cpp` CPU fallback if supported.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_stt_sensitivity.py tests/test_voice_stt.py -v`
Expected: PASS (excluding any hardware-skipped CUDA test if no GPU is present).

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/stt_service.py tests/test_stt_sensitivity.py
git commit -m "feat(stt): add 90Hz speech high-pass filter and bilingual Manglish Whisper tuning"
```

---

### Task 2: Slang, Code-Switching & Acoustic-Slip Normalization (Android + Backend)

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/utils/CampusSpeechCorrector.kt:14-160`
- Modify: `AI/campus_nlp.py:170-220`
- Create: `app/src/test/java/com/example/aiguidance_bot/utils/CampusSpeechCorrectorTest.kt`
- Test: `tests/test_voice_stt.py`

**Interfaces:**
- Consumes: `CampusSpeechCorrector.correct(rawText: String): String` (or existing public entry point in `CampusSpeechCorrector.kt`) and `CampusNLP.preprocess(...)`
- Produces: Normalized strings preserving `"Clear Room"` and general English chitchat while fixing `"where its"`, `"program lab"`, and casual Manglish connectors (`"camne"` → `"macam mana"`, `"nak pi"` → `"nak pergi"`, `"kat mana"` → `"dekat mana"`).

- [ ] **Step 1: Inspect `CampusSpeechCorrector.kt` lines 160-195 to confirm exact public method signature**

Read `app/src/main/java/com/example/aiguidance_bot/utils/CampusSpeechCorrector.kt` lines 160-195.

- [ ] **Step 2: Write failing unit tests**

1. Create `app/src/test/java/com/example/aiguidance_bot/utils/CampusSpeechCorrectorTest.kt` testing:
   - `"where its the clear room"` → `"where is the clear room"` (must NOT become `"Bilik Kuliah"`!)
   - `"where program lab"` → `"where Programming Lab 1"`
   - `"camne nak pi ai lab"` → `"macam mana nak pergi AI Lab 1"`
   - `"how to be a good person"` → `"how to be a good person"` (unchanged)
   - `"can you help me"` → `"can you help me"` (unchanged)
2. Add a test in `tests/test_voice_stt.py` verifying `CampusNLP` resolves `"where its the clear room"` to `Clear Room` (`B_D_L2_FTMK_CLEAR_ROOM`) and `"macam mana nak pergi ai lab"` / `"camne nak pi ai lab"` to `AI Lab 1`.

- [ ] **Step 3: Run tests to verify they fail**

Run:
- `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.CampusSpeechCorrectorTest"`
- `pytest tests/test_voice_stt.py -v`
Expected: FAIL on the new `"where its the clear room"` / `"camne nak pi"` / `"program lab"` assertions.

- [ ] **Step 4: Implement slang & acoustic-slip rules in `CampusSpeechCorrector.kt` and `AI/campus_nlp.py`**

1. In `CampusSpeechCorrector.kt`:
   - Add `"where its"` / `"where it'?s"` / `"wheres"` normalization before location replacements (already partially in `cleanStuttersAndRepairs`; ensure `"where its"` without apostrophe is handled).
   - Add `"camne"` → `"macam mana"`, `"nak pi"` → `"nak pergi"`, `"kat mana"` → `"dekat mana"`, `"xtau"` / `"tak tau"` → `"tak tahu"` (word-boundary safe).
   - Ensure `"program lab"` (already covered by `prog(?:ram(?:ming)?)?\s*lab`) and `"clear room"` stays `"clear room"`.
2. In `AI/campus_nlp.py`:
   - Add `"camne"` → `"macam mana"`, `"nak pi"` → `"nak pergi"`, `"kat mana"` → `"dekat mana"`, `"where its"` → `"where is"` in preprocessing, keeping line 174 `(r'\b(?:bilik\s+)?clear(?:\s+room)?\b', 'clear room')` intact.

- [ ] **Step 5: Run tests to verify they pass**

Run:
- `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.CampusSpeechCorrectorTest"`
- `pytest tests/test_voice_stt.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/utils/CampusSpeechCorrector.kt AI/campus_nlp.py app/src/test/java/com/example/aiguidance_bot/utils/CampusSpeechCorrectorTest.kt tests/test_voice_stt.py
git commit -m "feat(nlp): add Manglish slang normalization and preserve Clear Room"
```

---

### Task 3: Android 6 Hardware Audio Effects & Adaptive Noise-Floor Calibration

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/utils/WavRecorder.kt:22-175,247-274`
- Create: `app/src/test/java/com/example/aiguidance_bot/utils/WavRecorderThresholdTest.kt`

**Interfaces:**
- Consumes: `WavRecorder.startRecording(outputFile, onAmplitude, onSilenceDetected)`
- Produces:
  - `WavRecorder.computeAdaptiveThresholds(ambientRms: Double): Pair<Int, Int>` (companion/internal helper returning `(speechDetectThreshold, activeVoiceThreshold)` so threshold math is unit-tested on JVM without needing Android hardware)
  - Safe `NoiseSuppressor`, `AutomaticGainControl`, `AcousticEchoCanceler` attachment & cleanup in `WavRecorder`

- [ ] **Step 1: Write failing JVM test `WavRecorderThresholdTest.kt`**

Test `WavRecorder.computeAdaptiveThresholds(ambientRms)`:
- Quiet room (`ambientRms = 10.0`): returns `speechDetect >= 20` and `activeVoice >= 40`.
- Noisy robot/hallway (`ambientRms = 120.0`): returns `speechDetect >= 180` and `activeVoice >= 240`, capped safely below `1200` so normal speech (`RMS ~400–1500`) still triggers speech and silence detection still fires when user stops talking.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.WavRecorderThresholdTest"`
Expected: FAIL (`Unresolved reference: computeAdaptiveThresholds`).

- [ ] **Step 3: Implement `computeAdaptiveThresholds`, `audiofx` attachment, and adaptive calibration in `WavRecorder.kt`**

1. Add `companion object { fun computeAdaptiveThresholds(ambientRms: Double): Pair<Int, Int> }` with clamped scaling:
   `speechDetect = (ambientRms * 1.8).toInt().coerceIn(22, 650)`
   `activeVoice = (ambientRms * 2.2).toInt().coerceIn(40, 850)`
2. In `startRecording`, after `AudioRecord` initializes (`record.audioSessionId`), safely attach `NoiseSuppressor`, `AutomaticGainControl`, and `AcousticEchoCanceler` if `isAvailable()` (wrapped in `try/catch` so unsupported Android 6 devices never crash). Release them in `stopRecording()`.
3. In `writePcmToWav`, measure ambient RMS over the first `200ms` (`recordingStartMs + 200L`) to compute adaptive thresholds via `computeAdaptiveThresholds(ambientRms)`, then apply them for `speechDetected` and `onSilenceDetected`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.utils.WavRecorderThresholdTest"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/utils/WavRecorder.kt app/src/test/java/com/example/aiguidance_bot/utils/WavRecorderThresholdTest.kt
git commit -m "feat(android): add Android 6 audiofx noise suppression and adaptive noise floor"
```

---

### Task 4: Prominent Tap-to-Talk Mic Button & Voice Overlay Cancel UI

**Files:**
- Modify: `app/src/main/res/layout/activity_main.xml:438-544,675-695`
- Modify: `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt:515-645,805-830,920-967`

**Interfaces:**
- Consumes: `WavRecorder.startRecording` / `stopRecording`
- Produces:
  - `btnVoiceInput` (`54dp x 54dp` high-contrast circular button in `activity_main.xml`)
  - `btnCancelVoice` inside `cardVoiceOverlay` in `activity_main.xml`
  - Unified `toggleTapToTalkVoice()` in `MainActivity.kt` used by both `btnVoiceInput` and `btnVoiceOption`

- [ ] **Step 1: Update `activity_main.xml`**

1. Make `btnVoiceInput` a **`54dp x 54dp`** high-contrast circular button (`@drawable/circle_primary`, white/sky-blue tint on `@drawable/ic_mic`, `padding="12dp"`, `contentDescription="Tap to speak"`). Update `etMessageInput` hint to `"Type or tap mic to speak..."` and `tvVoiceStatus` default text to `"Listening... tap mic to send"`.
2. Add a clear **`btnCancelVoice`** (`TextView` or `MaterialButton`, `"Cancel"`, red/slate styling) inside `cardVoiceOverlay`'s bottom row alongside `tvVoiceHint` (`"Auto-sends when you pause, or tap mic to send"`).

- [ ] **Step 2: Update `MainActivity.kt`**

1. Bind `btnCancelVoice = findViewById(R.id.btnCancelVoice)` and set `btnCancelVoice.setOnClickListener { finishVoiceCapture(cancel = true, enforceMinHold = false) }`.
2. Replace `btnVoiceInput.setOnTouchListener { ... }` (hold/slide-left) with `btnVoiceInput.setOnClickListener { toggleHandsFreeAudioRecording() }`, and update `toggleHandsFreeAudioRecording()` so `startVoiceCapture(handsFree = true)` enables `onSilenceDetected` auto-stop (or second tap to stop & send) with a pulsing visual tint on `btnVoiceInput` while recording.
3. Update all `"Type or hold mic to speak..."` strings in `MainActivity.kt` to `"Type or tap mic to speak..."`.

- [ ] **Step 3: Build Android APK & run all unit tests**

Run: `.\gradlew.bat testUserDebugUnitTest assembleUserDebug`
Expected: `BUILD SUCCESSFUL` with all unit tests passing.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/res/layout/activity_main.xml app/src/main/java/com/example/aiguidance_bot/MainActivity.kt
git commit -m "feat(ui): upgrade mic to 54dp Tap-to-Talk button with overlay Cancel button"
```
