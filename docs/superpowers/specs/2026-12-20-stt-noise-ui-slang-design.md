# Design: Android 6 / Robot Speech-to-Text, Mic UI, and Bilingual Slang Support

**Date:** 2026-12-20
**Status:** Ready for Approval
**Size:** Project (touches Android audio/UI, backend STT, and NLP correction)

---

## 1. Intent & Why

Users interacting with the robot on the Android 6 device currently hit three compounding problems:
1. **Background noise drowns out speech:** Fixed RMS thresholds (`rms >= 20` / `40`) and lack of Android hardware audio effects / backend noise filtering cause quiet or distant voices in noisy environments to be missed or garbled.
2. **Hard-to-click mic button:** The current mic (`btnVoiceInput` in `activity_main.xml`) is a `38dp` icon inside the text box that requires **hold-to-speak** (`>= 350ms`), causing quick taps to fail while hands-free mode is hidden in the attachment menu.
3. **English + Malay + slang misrecognition:** Whisper's auto-detect pass currently omits `CAMPUS_INITIAL_PROMPT`, forces pure `"en"` fallback when Malay confidence is `< 0.92`, and lacks Manglish/casual slang mappings (e.g., *"macam mana nak pergi ai lab"*, *"where program lab"*, *"where its the clear room"*).

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Improve voice capture clarity and speech-activity detection on Android 6 (`minSdk = 23`) and robot hardware in noisy environments.
- Make the mic button large, unmistakable, and effortless to tap on screen (Tap-to-Talk primary flow with auto-stop on silence or second tap, plus clear listening feedback).
- Improve Whisper transcription and post-processing accuracy for **mostly-English + Malay code-switching, casual phrasing, and local campus slang**.

### Non-Goals
- Switching to a paid cloud STT API (Google Cloud, OpenAI Whisper API, etc.).
- Requiring heavy new external Python denoising libraries (`rnnoise`, `noisereduce`) or downloading larger multi-GB Whisper models.
- Redesigning the entire chat screen outside the bottom input bar and voice overlay.

### Anti-Goals
- Breaking offline/LAN robot operation by adding internet-only dependencies.
- Over-aggressive noise gating that clips soft word onsets (e.g., *"hello"*, *"how"*).
- Over-correcting normal English chitchat (e.g., *"how to be a good person"*, *"can you help me"*) into campus locations.

---

## 3. Constraints
- **Android Compatibility:** Must run on `minSdk = 23` (Android 6.0) through `targetSdk = 35`. Hardware audio effects (`NoiseSuppressor`, `AutomaticGainControl`, `AcousticEchoCanceler`) must check `isAvailable()` and fail safely if unsupported by the device/emulator.
- **Latency:** Keep backend STT fast (~0.2–0.5s on GPU, sub-second on CPU) so robot voice interaction remains conversational.
- **Existing API Contract:** Keep the `/api/v1/assistant/voice` (and preview) endpoints backward-compatible.

---

## 4. Approaches Considered

| Approach | Summary | Tradeoffs | Decision |
|---|---|---|---|
| **1. Upgrade Existing Local Pipeline** | Android 6 `audiofx` + adaptive noise floor + lightweight backend DSP filter; large Tap-to-Talk mic button; bilingual Manglish Whisper prompt + relaxed `en` fallback + expanded slang/acoustic corrector. | Fast, offline/LAN-ready, zero API cost, minimal dependencies; slightly less accurate than `large-v3` on extreme noise. | **Selected** |
| **2. Heavyweight Local Model + External Denoiser** | Same Android/UI changes + `large-v3-turbo` / `medium` + `noisereduce` / `rnnoise`. | Higher accuracy on heavy noise, but noticeably slower latency and extra package/model setup. | Rejected |
| **3. Cloud STT API (`en-MY` / `ms-MY`)** | Same Android/UI changes + cloud STT API. | Best out-of-the-box Manglish, but requires internet, API keys, billing, and fails in campus Wi-Fi dead zones. | Rejected |

---

## 5. Decided Architecture & Changes

### A. Android 6 & Robot Audio Clarity (`WavRecorder.kt` + `stt_service.py`)
1. **Android 6 Hardware Audio Effects (`WavRecorder.kt`):**
   - When `AudioRecord` initializes, attach `NoiseSuppressor`, `AutomaticGainControl`, and `AcousticEchoCanceler` using `audioRecord.audioSessionId` whenever `*.isAvailable()` is true; release them cleanly on `stopRecording()`.
2. **Adaptive Noise-Floor Calibration (`WavRecorder.kt`):**
   - Replace hardcoded `rms >= 20` / `rms >= 40` with an adaptive baseline: sample ambient RMS during the first ~200ms of recording (clamped to a safe floor/ceiling) and trigger speech/silence relative to the measured noise floor (e.g., `speechThreshold = max(25, ambientRms * 2.2)`).
   - Keep `hasSpeechDetected()` reliable so noisy rooms neither falsely block silence detection nor trigger on pure background hum.
3. **Backend Speech-Band Filtering & Noise Gate (`stt_service.py`):**
   - In `_ensure_16k_mono_wav`, apply a lightweight NumPy/SciPy-free (pure NumPy FFT or 1st/2nd-order IIR) high-pass filter (~85–100Hz) to strip robot motor/fan rumble, and a soft noise gate / RMS normalization before Whisper inference, preserving soft `/h/` onsets.

### B. Prominent Tap-to-Talk Mic UI (`activity_main.xml` & `MainActivity.kt`)
1. **Larger, High-Contrast Mic Button (`activity_main.xml`):**
   - Promote `btnVoiceInput` from a `38dp` icon inside the `EditText` container to a prominent **`52dp–56dp` circular/pill button** with a distinct high-contrast background and clear microphone icon (`ic_mic`) so users on a robot-mounted tablet can tap it effortlessly.
   - Add a subtle visual listening state (pulsing ring / active color tint) when recording is active.
2. **Tap-to-Talk Primary Interaction (`MainActivity.kt` & `activity_main.xml`) *(Our Call)*:**
   - Replace the hold-only `OnTouchListener` on `btnVoiceInput` with **Pure Tap-to-Talk** (`OnClickListener`):
     - **Tap once** → starts recording immediately (no 350ms minimum-hold rejection).
     - **Auto-stop on silence** (via `WavRecorder`'s `onSilenceDetected`) OR **tap again** → stops and sends audio to AI.
   - Add an explicit **Cancel** button inside `cardVoiceOverlay` in `activity_main.xml` so users can abort anytime without needing a slide-left gesture.
   - Have `btnVoiceOption` (`"AI Whisper Voice"` in the `+` menu) trigger this same Tap-to-Talk + silence auto-stop flow for consistent behavior.

### C. Bilingual English/Malay & Slang Recognition (`stt_service.py`, `CampusSpeechCorrector.kt`, `AI/campus_nlp.py`)
1. **Bilingual Manglish Prompting (`stt_service.py`):**
   - Expand `CAMPUS_INITIAL_PROMPT` to include natural English + Malay + campus phrasing (e.g., *"Show me where is AI Lab, Programming Lab, Bilik Kuliah, Dewan Kuliah, C-ACT, library, toilet. Macam mana nak pergi, dekat mana, tolong tunjukkan."*).
   - Pass `CAMPUS_INITIAL_PROMPT` on the **first auto-detect Whisper pass** (currently `None` when `fw_lang` is `None`), and also on `whisper.cpp` CPU fallback.
2. **Code-Switching Language Fallback (`stt_service.py`):**
   - Relax the `en` override when Whisper detects `ms` or `id` on mixed Manglish sentences (only re-run in `en` if `avg_logprob` is very poor or `ms`/`id` confidence is genuinely low, rather than overriding whenever `language_probability < 0.92`).
   - Use `beam_size=2` on GPU `faster-whisper` when latency permits for better accent/slang decoding without hurting sub-second feel.
3. **Slang & Acoustic-Slip Normalization (`CampusSpeechCorrector.kt` & `AI/campus_nlp.py`):**
   - Add common Malaysian English / Malay casual & acoustic-slip rules while keeping general English and real room names intact:
     - `"where its"` / `"where it is the"` → `"where is"` / `"where is the"`
     - *(Our Call)* Keep `"clear room"` / `"bilik clear"` mapped to the real **`Clear Room` (`Bilik CLeaR FTMK`, `B_D_L2_FTMK_CLEAR_ROOM`)** in `AI/campus_nlp.py` (do **not** rewrite `"clear room"` to `"Bilik Kuliah"`), while keeping `"billy kulia"` / `"billie kulia"` → `"Bilik Kuliah"`.
     - `"program lab"` / `"prog lab"` → `"Programming Lab"`
     - Casual Malay/Manglish navigation connectors: `"macam mana"` / `"camne"`, `"nak pergi"` / `"nak pi"`, `"kat mana"` / `"dekat mana"` normalized cleanly for `CampusNLP` intent/entity matching.

---

## 6. Left to the Builder
- Exact DP dimensions, colors, and pulse animation timings for `btnVoiceInput` in `activity_main.xml` and `MainActivity.kt`.
- Exact high-pass filter coefficients and adaptive noise-floor multiplier tuning in `WavRecorder.kt` and `stt_service.py` (verified against `tests/test_stt_sensitivity.py` and `tests/test_voice_stt.py`).
- Unit tests for new slang/acoustic-slip cases in `CampusSpeechCorrector` (`SpeechSanitizerTest.kt` or new `CampusSpeechCorrectorTest.kt`) and `tests/test_stt_sensitivity.py` / `tests/test_voice_stt.py`.
