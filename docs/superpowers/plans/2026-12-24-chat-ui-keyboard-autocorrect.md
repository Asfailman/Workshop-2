# Chat UI Keyboard Awareness, Stop Button & Domain Autocorrect Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the chat input bar rise cleanly above the soft keyboard, convert the send button into an active Stop button during AI generation (cancelling OkHttp + coroutine + TTS), and add 3-mode on-device domain autocorrect (auto-replace on space, live suggestion bar, auto-fix on send) mirrored with split-word repair in `AI/campus_nlp.py`.

**Architecture:** Three focused changes built on existing patterns: (1) consume `WindowInsetsCompat.Type.ime()` in `MainActivity`'s root insets listener, (2) bridge coroutine cancellation to OkHttp `Call.cancel()` via `suspendCancellableCoroutine` in `ApiService` and track `activeRequestJob` in `ChatViewModel`, and (3) add a zero-dependency `CampusAutoCorrector` Kotlin object backed by `FtmkLocationDatabase.rooms` + curated bilingual/FAIX vocabulary with boundary-shift repair and Damerau-Levenshtein matching, plus a matching `CampusNLP.repair_split_words` method in Python.

**Tech Stack:** Android Kotlin (XML layouts, `AppCompatActivity`, `WindowInsetsCompat`, OkHttp, Kotlin Coroutines), JUnit 4, Python 3 (`pytest`).

**Spec:** [docs/superpowers/specs/2026-12-24-chat-ui-keyboard-autocorrect-design.md](../specs/2026-12-24-chat-ui-keyboard-autocorrect-design.md)

## Global Constraints

- Zero new external Android or Python dependencies.
- Never auto-replace valid English words, Malay words, or campus acronyms (`FAIX`, `UTeM`, `FTMK`, `AI`, `BK`, `DK`, `C-ACT`).
- Never leave orphaned OkHttp calls or let a cancelled request overwrite `_isLoading` for a newer request or trigger `LocalFallbackResponder`.
- Preserve existing push-to-talk voice capture and robot patrol/idle timer flows in `MainActivity`.
- Work on both tablet kiosk and phone screen sizes.

## Review Focus

- Input with trailing punctuation after a typo (e.g., `"libary?"` or `"toliet,"`) must fix the word and preserve punctuation.
- Multiple consecutive spaces or leading/trailing whitespace must not cause `IndexOutOfBoundsException` or corrupt cursor position in `autoReplaceLastTokens`.
- Cancelling a request immediately followed by sending a new message must not let the first request's `finally` block turn off `_isLoading` or append `"Response stopped."` after the new reply.
- Two valid adjacent short words (e.g., `"in ai"`, `"to bk"`, `"at dk"`, `"di ke"`) must NOT be merged/re-split by `repairSplitWords`.
- Single-character or numeric tokens (room numbers like `"bk 2"`, `"ai lab 1"`) must never be altered by fuzzy matching.

---

### Task 1: On-Device `CampusAutoCorrector` Engine + Unit Tests

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/utils/CampusAutoCorrector.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/utils/CampusAutoCorrectorTest.kt`

**Interfaces:**
- Consumes: `FtmkLocationDatabase.rooms` (`nameEnglish`, `nameMalay`, `block`, `category`)
- Produces:
  - `data class AutoReplaceResult(val updatedText: String, val newCursorPos: Int, val originalSegment: String, val replacementSegment: String)`
  - `data class CorrectionSuggestion(val label: String, val fullText: String)`
  - `data class SendCorrectionResult(val correctedText: String, val wasChanged: Boolean, val originalText: String)`
  - `object CampusAutoCorrector`:
    - `fun repairSplitWords(text: String): String`
    - `fun autoReplaceLastTokens(text: String, cursorPos: Int): AutoReplaceResult?`
    - `fun suggest(text: String): List<CorrectionSuggestion>`
    - `fun correctOnSend(text: String): SendCorrectionResult`

- [ ] **Step 1: Write the failing unit tests in `CampusAutoCorrectorTest.kt`**

Cover:
- `repairSplitWords("th eai")` == `"the ai"`
- `repairSplitWords("where is th eai lab")` == `"where is the ai lab"` (or `"where is the AI lab"` preserving case)
- `repairSplitWords("in ai")` == `"in ai"` and `repairSplitWords("to bk 2")` == `"to bk 2"` (valid pairs untouched)
- `autoReplaceLastTokens("libary ", 7)` returns `updatedText == "library "`
- `autoReplaceLastTokens("th eai ", 7)` returns `updatedText == "the ai "`
- `autoReplaceLastTokens("libary? ", 8)` preserves `?` (`"library? "`)
- `autoReplaceLastTokens("   ", 3)` returns `null` without throwing
- `autoReplaceLastTokens("saya nak ke tandas ", 19)` returns `null`
- `suggest("billy kulia")` contains a suggestion with `"Bilik Kuliah"`
- `correctOnSend("where is th eai libary")` returns `wasChanged == true`, `correctedText` containing `"the ai"` and `"library"`
- `correctOnSend("FAIX UTeM Bilik Kuliah 2")` returns `wasChanged == false`

- [ ] **Step 2: Run unit test to verify it fails**

Run: `.\gradlew.bat testDebugUnitTest --tests "com.example.aiguidance_bot.utils.CampusAutoCorrectorTest"`
Expected: FAIL (class not found).

- [ ] **Step 3: Implement `CampusAutoCorrector.kt`**

Build the domain vocabulary once lazily from `FtmkLocationDatabase.rooms` + curated English/Malay campus words + explicit high-confidence typo map (`libary`→`library`, `toliet`→`toilet`, `teh`→`the`, `wiht`→`with`, `fiax`→`FAIX`, `utme`→`UTeM`, `ftkm`→`FTMK`, etc.) + common merged-word splits (`theai`→`the ai`, `ailab`→`AI Lab`).
- Implement Damerau-Levenshtein distance (allowing adjacent transpositions).
- In `repairSplitWords`: for each adjacent alphabetic token pair `(a, b)`, skip if both are already valid known words or contain digits; otherwise concatenate `combined = a + b` and test split offsets (1–2 chars from original boundary first, then remaining interior splits with len ≥ 2) returning the first split where both halves are in the vocabulary (preserving punctuation).
- In `autoReplaceLastTokens`: inspect only the token(s) immediately before the trailing space at `cursorPos`, applying exact typo map, boundary-shift repair, or unambiguous distance-1 correction (word length ≥ 4). Return `null` when unchanged or out of bounds.
- In `suggest`: return up to 3 deduplicated `CorrectionSuggestion` items for fuzzy domain matches (distance 1–2), phrase normalizations (`billy kulia`→`Bilik Kuliah`, `soft eng`→`Software Engineering Lab`), or split-word fixes.
- In `correctOnSend`: run `repairSplitWords`, then `CampusSpeechCorrector.cleanStuttersAndRepairs`/safe phrase fixes, then exact/unambiguous typo corrections preserving trailing punctuation and original acronyms.

- [ ] **Step 4: Run unit tests to verify they pass**

Run: `.\gradlew.bat testDebugUnitTest --tests "com.example.aiguidance_bot.utils.CampusAutoCorrectorTest"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/utils/CampusAutoCorrector.kt app/src/test/java/com/example/aiguidance_bot/utils/CampusAutoCorrectorTest.kt
git commit -m "feat: add on-device CampusAutoCorrector with space-shift repair"
```

---

### Task 2: Cancellable OkHttp Calls & Stop Generation in `ApiService` and `ChatViewModel`

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/data/ApiService.kt`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/ChatViewModel.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/ui/ChatViewModelStopTest.kt` (or JVM test with fake `ChatRepository`)

**Interfaces:**
- Produces:
  - `ApiService`: `sendMessageDetailed()` and `sendVoiceRequestBody()` cancel the OkHttp `Call` on coroutine cancellation and rethrow `CancellationException`.
  - `ChatViewModel.stopGeneration()`

- [ ] **Step 1: Add `suspendCancellableCoroutine` OkHttp helper in `ApiService.kt`**

Add a private `suspend fun OkHttpClient.executeCancellable(request: Request): Response` using `enqueue` + `cont.invokeOnCancellation { call.cancel() }`. Use it inside `sendMessageDetailed()` and `sendVoiceRequestBody()`, rethrowing `CancellationException` before the fallback `catch (e: Exception)` block.

- [ ] **Step 2: Track `activeRequestJob` & add `stopGeneration()` in `ChatViewModel.kt`**

- Add `private var activeRequestJob: Job? = null`.
- In `sendMessage(text)` and `sendVoiceAudio(...)`: cancel any prior `activeRequestJob`, capture `val currentJob = viewModelScope.launch { ... }`, assign `activeRequestJob = currentJob`.
- In `catch (e: CancellationException) { throw e }`.
- In `finally`: only set `_isLoading.value = false` and `activeRequestJob = null` if `activeRequestJob === currentJob` (prevents an older cancelled job from clearing state for a newer request).
- Add `fun stopGeneration()`:
  - If `activeRequestJob == null && _isLoading.value != true`, return early.
  - Cancel `activeRequestJob` and set `activeRequestJob = null`.
  - Set `_isLoading.value = false`.
  - Append `ChatMessage(text = "Response stopped.", sender = Sender.AI)` to `_messages`.

- [ ] **Step 3: Write and run unit test verifying stop cancellation & race guard**

Create `app/src/test/java/com/example/aiguidance_bot/ui/ChatViewModelStopTest.kt` checking:
- Calling `stopGeneration()` sets `isLoading` to `false` and appends `"Response stopped."`.
- Calling `stopGeneration()` while idle does nothing (no extra message).

Run: `.\gradlew.bat testDebugUnitTest --tests "com.example.aiguidance_bot.ui.ChatViewModelStopTest"`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/data/ApiService.kt app/src/main/java/com/example/aiguidance_bot/ui/ChatViewModel.kt app/src/test/java/com/example/aiguidance_bot/ui/ChatViewModelStopTest.kt
git commit -m "feat: support cancelling in-flight AI chat requests"
```

---

### Task 3: Keyboard Insets, Stop Button UI & Live Autocorrect Bar in `MainActivity`

**Files:**
- Create: `app/src/main/res/drawable/ic_stop.xml`
- Modify: `app/src/main/res/layout/activity_main.xml`
- Modify: `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`

**Interfaces:**
- Consumes: `CampusAutoCorrector`, `ChatViewModel.stopGeneration()`

- [ ] **Step 1: Add `ic_stop.xml` vector drawable**

Create a 24dp vector drawable with a centered white rounded square (`M7,7h10v10H7z` or rounded rect path).

- [ ] **Step 2: Add `layoutAutoCorrectBar` to `activity_main.xml`**

Place a slim horizontal `LinearLayout` (`@+id/layoutAutoCorrectBar`, `visibility="gone"`) above `quickChipsScroll` (and re-anchor `progressBar`, `cardAttachmentMenu`, and `cardVoiceOverlay` above `layoutAutoCorrectBar` so nothing overlaps). Inside, add a `"Did you mean:"` `TextView` and a `HorizontalScrollView` containing `@+id/containerAutoCorrectChips`.

- [ ] **Step 3: Update `MainActivity.kt` for keyboard insets, Stop button, and 3-mode autocorrect**

1. **Keyboard IME insets:** In `ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main))`:
   - Read `systemBars` and `ime = insets.getInsets(WindowInsetsCompat.Type.ime())`.
   - Set bottom padding to `maxOf(systemBars.bottom, ime.bottom)`.
   - If `ime.bottom > 0`, `recyclerView.post { ... scrollToPosition(itemCount - 1) }`.
2. **Stop button state:** In `chatViewModel.isLoading.observe(this)`:
   - Keep `btnSend.isEnabled = true` and `btnSend.alpha = 1.0f`.
   - When `isLoading == true`: `btnSend.setImageResource(R.drawable.ic_stop)`, tint background `#DC2626`, `contentDescription = "Stop response"`.
   - When `isLoading == false`: `btnSend.setImageResource(R.drawable.ic_send)`, restore primary background tint (`#1987b8`), `contentDescription = "Send message"`.
   - In `btnSend.setOnClickListener`: if `chatViewModel.isLoading.value == true`, call `stopSpeech()` and `chatViewModel.stopGeneration()` and return.
3. **3-mode autocorrect wiring:**
   - Guard with `private var isApplyingAutoCorrect = false`.
   - In `etMessageInput`'s `TextWatcher.afterTextChanged`:
     - On trailing `' '`, call `CampusAutoCorrector.autoReplaceLastTokens(...)` and replace if non-null.
     - Refresh `layoutAutoCorrectBar` with `CampusAutoCorrector.suggest(...)` as tappable chips.
   - In `btnSend.setOnClickListener`: run `CampusAutoCorrector.correctOnSend(text)`, send `result.correctedText`, and if `result.wasChanged` show a short `Toast` (`"Auto-corrected: \"${result.originalText}\" → \"${result.correctedText}\""`).

- [ ] **Step 4: Compile & run Android unit tests**

Run: `.\gradlew.bat testDebugUnitTest assembleDebug`
Expected: BUILD SUCCESSFUL.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/res/drawable/ic_stop.xml app/src/main/res/layout/activity_main.xml app/src/main/java/com/example/aiguidance_bot/MainActivity.kt
git commit -m "feat: add keyboard IME resize, stop button, and live autocorrect UI"
```

---

### Task 4: Mirror Misplaced-Space Repair in `AI/campus_nlp.py`

**Files:**
- Modify: `AI/campus_nlp.py`
- Test: `tests/test_campus_nlp_autocorrect.py`

**Interfaces:**
- Produces: `CampusNLP.repair_split_words(cls, text: str) -> str`

- [ ] **Step 1: Write failing Python tests in `tests/test_campus_nlp_autocorrect.py`**

Test:
- `CampusNLP.repair_split_words("th eai")` == `"the ai"`
- `CampusNLP.repair_split_words("where is th eai lab")` == `"where is the ai lab"`
- `CampusNLP.repair_split_words("in ai")` == `"in ai"` (valid pair untouched)
- `CampusNLP.preprocess_text("where is th eai")` contains `"the ai"`

- [ ] **Step 2: Run pytest to verify it fails**

Run: `pytest tests/test_campus_nlp_autocorrect.py -v`
Expected: FAIL (`AttributeError: type object 'CampusNLP' has no attribute 'repair_split_words'`).

- [ ] **Step 3: Implement `repair_split_words` in `AI/campus_nlp.py`**

Build a small combined vocabulary set from `cls.get_domain_vocabulary()[0]` + common short English/Malay words (`the`, `ai`, `to`, `in`, `at`, `is`, `of`, `on`, `my`, `me`, `di`, `ke`, `nak`, `where`, `what`, `how`, `lab`, `labs`, etc.), repair adjacent alphabetic pairs where at least one token is invalid and shifting the space produces two valid words, and call it in `preprocess_text` right before `align_to_domain_vocabulary`.

- [ ] **Step 4: Run pytest to verify it passes**

Run: `pytest tests/test_campus_nlp_autocorrect.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add AI/campus_nlp.py tests/test_campus_nlp_autocorrect.py
git commit -m "feat: mirror split-word typo repair in CampusNLP"
```
