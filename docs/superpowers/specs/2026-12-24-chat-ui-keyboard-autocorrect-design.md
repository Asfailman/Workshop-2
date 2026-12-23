# Chat UI Keyboard Awareness, Stop Button & Domain Autocorrect — Design

**Date:** 2026-12-24
**Status:** Draft (awaiting approval)

## Intent & Why

On the Campus Guide Bot Android chat screen (`MainActivity`), three UX issues hurt day-to-day typing and interaction:
1. The soft keyboard covers the chat input bar, quick suggestion chips, and welcome message because `enableEdgeToEdge()` is active while the window insets listener only pads `systemBars()`, ignoring `ime()`.
2. Once a question is sent, `btnSend` simply disables itself and the user has no way to stop/cancel an in-flight AI request (unlike modern Gen AI chatboxes).
3. Typed user queries have no autocorrect or typo assistance; `CampusSpeechCorrector` and `AI/campus_nlp.py` only handle voice transcripts, and neither fixes misplaced-space typos such as `"th eai"` → `"the ai"`.

## Goals

- Push the chat input bar, quick chips, and chat list smoothly above the soft keyboard when it opens, and return them to the bottom when the keyboard closes.
- Turn `btnSend` into an active **Stop** button while a response is loading, cancelling both the coroutine and the underlying OkHttp network call (and stopping any active TTS speech).
- Add fast, offline-capable, domain-aware autocorrect combining all three user-facing modes:
  1. **Auto-replace on space** for high-confidence typos and space-shift pairs (e.g., `"th eai"` → `"the ai"`, `"libary"` → `"library"`, `"toliet"` → `"toilet"`).
  2. **Live suggestion strip** above the input bar showing medium-confidence campus/NLP corrections as tappable chips.
  3. **Auto-fix on send** as a final pass (catching the last word without a trailing space and multi-word phrases), with a subtle `"Corrected from: ..."` hint when changes were applied.
- Mirror the misplaced-space / domain-typo repair in `AI/campus_nlp.py` so backend text/voice queries stay consistent.

## Non-Goals

- Integrating a large neural language model or third-party cloud spell-checker API.
- Replacing the Android system keyboard's own autocorrect dictionary.
- Changing voice push-to-talk behavior or the robot patrol/idle timer flow.

## Anti-Goals

- Auto-replacing valid Malay words, English words, or campus acronyms (`FAIX`, `UTeM`, `FTMK`, `AI`, `BK`, `DK`, `C-ACT`) with wrong words while the user is typing.
- Introducing network latency on keystrokes or breaking offline fallback chat.
- Leaving orphaned background OkHttp calls that append a stale AI reply after the user tapped **Stop**.

## Constraints

- Android Kotlin app using ViewBinding/findViewById XML layouts (`activity_main.xml`), `AppCompatActivity` with `enableEdgeToEdge()`, OkHttp, and Kotlin Coroutines (`viewModelScope`).
- Zero new external Android or Python dependencies required.
- Must work cleanly on both tablet kiosk and phone screen sizes.

## Approaches Considered

| Approach | Summary | Trade-offs | Decision |
|----------|---------|------------|----------|
| **Option A: On-Device Kotlin Engine + Backend Mirror** | New `CampusAutoCorrector.kt` driven by `FtmkLocationDatabase.rooms` + curated bilingual/FAIX vocabulary, space-shift repair, and Damerau-Levenshtein edit distance. Mirror the space-shift repair in `AI/campus_nlp.py`. | Zero latency on every keystroke, works offline, no new dependencies. Uses dictionary + fuzzy/boundary NLP rather than a neural LM. | **Picked** |
| **Option B: Backend Python NLP Endpoint** | Add `/api/v1/assistant/autocorrect` and call it debounced over HTTP/ngrok as the user types. | Centralizes logic on server, but adds noticeable network lag on every word/space and breaks offline. | Rejected |

## Design

### 1. Keyboard-Aware Layout (`MainActivity.kt`)
- In `ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main))`:
  - Read `systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())` and `ime = insets.getInsets(WindowInsetsCompat.Type.ime())`.
  - Apply bottom padding `maxOf(systemBars.bottom, ime.bottom)` so `layoutInput` sits flush above the keyboard when open and drops back to the navigation bar when closed.
  - When `ime.bottom > 0`, post-scroll `recyclerViewChat` to the latest message so the active chat stays visible above the input bar.
  - Return `insets`.

### 2. Gen-AI Stop Button (`ApiService.kt`, `ChatViewModel.kt`, `MainActivity.kt`, `ic_stop.xml`)
- Add a clean vector drawable `app/src/main/res/drawable/ic_stop.xml` (white rounded square centered for the circular button).
- **ApiService.kt:** Use `suspendCancellableCoroutine` around `client.newCall(request).enqueue(...)` for `sendMessageDetailed()` and `sendVoiceRequestBody()` so coroutine cancellation immediately calls `call.cancel()` on OkHttp. Catch `CancellationException` and rethrow it so it never triggers `LocalFallbackResponder`.
- **ChatViewModel.kt:**
  - Track `private var activeRequestJob: Job? = null`.
  - Add `fun stopGeneration()`:
    - Cancels `activeRequestJob` and clears it.
    - Sets `_isLoading.value = false`.
    - Appends a concise AI message `"Response stopped."` so the user gets clear feedback.
  - Guard `finally` blocks so a cancelled older request cannot clear `_isLoading` for a newer request.
- **MainActivity.kt:**
  - When `isLoading == true`: keep `btnSend` **enabled** (`alpha = 1.0f`), switch icon to `ic_stop` with a distinct dark/red tint (or `bg_stop_circle` / `backgroundTintList`), and update `contentDescription` to `"Stop response"`.
  - When `isLoading == false`: restore `ic_send`, primary color background, and `"Send message"`.
  - In `btnSend.setOnClickListener`: if `chatViewModel.isLoading.value == true`, call `stopSpeech()` and `chatViewModel.stopGeneration()` and return immediately.

### 3. Three-Mode Domain Autocorrect (`CampusAutoCorrector.kt`, `activity_main.xml`, `MainActivity.kt`, `AI/campus_nlp.py`)
- Create `app/src/main/java/com/example/aiguidance_bot/utils/CampusAutoCorrector.kt`:
  - **Vocabulary:** Built once from:
    - All tokens and names from `FtmkLocationDatabase.rooms` (`nameEnglish`, `nameMalay`, `block`, `category`).
    - Core English + Malay campus/conversational words (`the`, `is`, `where`, `how`, `to`, `ai`, `lab`, `labs`, `faix`, `utem`, `ftmk`, `library`, `toilet`, `food`, `lobby`, `cafe`, `surau`, `stairs`, `lift`, `bilik`, `kuliah`, `dewan`, `makmal`, `di`, `mana`, `ke`, `saya`, `nak`, `tandas`, `perpustakaan`, etc.).
    - Explicit high-confidence typo map (`libary`→`library`, `toliet`→`toilet`, `teh`→`the`, `wiht`→`with`, `fiax`→`FAIX`, `utme`→`UTeM`, `ftkm`→`FTMK`, etc.).
  - **Misplaced-Space / Boundary Repair (`repairSplitWords`):**
    - Given two adjacent tokens `(a, b)`, concatenate `combined = a + b`.
    - Test all split positions `k` (offset from original split by 1–2 chars first) where both `left = combined.substring(0, k)` and `right = combined.substring(k)` are known vocabulary words and `(a, b)` is not already two valid known words (e.g., `"th"` + `"eai"` → `"th"` invalid, `"eai"` invalid, split at `k=3` gives `"the"` + `"ai"`, both valid → `"the ai"`).
    - Also handles exact known multi-word phrases and merged-word splits (e.g., `"theai"` → `"the ai"`, `"ailab"` → `"AI Lab"`).
  - **Fuzzy Matching (Damerau-Levenshtein):**
    - Computes edit distance allowing insertions, deletions, substitutions, and adjacent transpositions.
    - High confidence (auto-replace): exact typo map hit, valid boundary split (`"th eai"` → `"the ai"`), or distance 1 with word length ≥ 4 matching a single unambiguous domain word.
    - Medium confidence (live suggestion): distance 1–2 fuzzy match or room/phrase normalization (e.g., `"billy kulia"` → `"Bilik Kuliah"`, `"soft eng"` → `"Software Engineering Lab"`).
  - **API:**
    - `autoReplaceLastTokens(text: String, cursorPos: Int): AutoReplaceResult?` — called on trailing space (with a re-entrancy guard in `TextWatcher`).
    - `suggest(text: String): List<CorrectionSuggestion>` — returns up to 3 tappable suggestions for the live suggestion strip.
    - `correctOnSend(text: String): SendCorrectionResult` — runs full pipeline (boundary repair + `CampusSpeechCorrector.correctTranscript` safe rules + fuzzy typo fixes) and returns `(correctedText, wasChanged, originalText)`.
- **UI (`activity_main.xml`):**
  - Add a slim horizontal suggestion bar (`layoutAutoCorrectBar`, `visibility="gone"`) directly above `quickChipsScroll` (and below `progressBar` / `cardVoiceOverlay`).
  - Contains a small `"Did you mean:"` label + tappable chip button(s) to apply the suggestion directly into `etMessageInput` (preserving cursor at end).
- **MainActivity.kt:**
  - Wire `TextWatcher.afterTextChanged` with a `isApplyingAutoCorrect` boolean guard:
    - When the user types a space (`' '`), run `autoReplaceLastTokens(...)` and replace if high confidence.
    - Otherwise, refresh `layoutAutoCorrectBar` with `CampusAutoCorrector.suggest(...)`.
  - In `btnSend.setOnClickListener`:
    - Run `CampusAutoCorrector.correctOnSend(text)`.
    - Send `correctedText`. If `wasChanged`, show a brief non-blocking `Toast` (e.g., `"Auto-corrected: \"th eai\" → \"the ai\""`).
- **Backend Mirror (`AI/campus_nlp.py`):**
  - Add `repair_split_words(cls, text: str) -> str` to `CampusNLP` and call it inside `preprocess_text`, using `get_domain_vocabulary()` + common short words (`the`, `ai`, `to`, `in`, `at`, `is`, `of`, `on`, `my`, `me`, `di`, `ke`, `nak`, etc.) so backend-only callers get the same `"th eai"` → `"the ai"` fix.

## Verification & Testing

- JVM unit tests for `CampusAutoCorrector`:
  - `"th eai"` → `"the ai"` (space-shift repair)
  - `"where is th eai lab"` → `"where is the AI Lab"` / `"where is the ai lab"`
  - `"libary"`, `"toliet"`, `"fiax"`, `"teh"` auto-correction
  - Valid Malay/English words and acronyms (`"FAIX"`, `"UTeM"`, `"Bilik Kuliah 2"`, `"saya nak ke tandas"`) remain untouched.
  - Suggestion chip output for ambiguous/fuzzy terms.
- Python unit tests for `CampusNLP.repair_split_words`.
- Build/compile check for Android (`./gradlew testDebugUnitTest` / `assembleDebug` as supported in environment).

## Left to the Builder

- Exact color hex for the Stop button state (e.g., `#DC2626` red or `#0F172A` slate circle) and chip styling to match the existing theme (`#1987b8` primary, `#F8FAFC` background).
- Exact curated word list additions for high-frequency English/Malay typing typos.
- Whether `btnSend` uses `setImageResource` + `backgroundTintList` to switch between Send and Stop cleanly.
