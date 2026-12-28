# FAIX Chatbot Response Polish & Full Testing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Polish the FAIX campus guidance chatbot so it acts like a warm, helpful human concierge for students and visitors, answers general questions naturally via Ollama, suggests related FAIX rooms when a requested room doesn't exist, responds with *"Sorry, I'm a guidance robot..."* when it genuinely cannot answer, and passes a comprehensive `pytest` suite.

**Architecture:** All conversational routing, unknown-room fallback matching, and response formatting live in `AssistantService` (`module_1_back_end/backend/services/assistant_service.py`), while open-ended LLM chat and structured campus NLU live in `NLPModule` (`AI/nlp_module.py`). Unknown rooms leverage `RecommendationEngine` and `KnowledgeBaseRepository` to suggest real FAIX alternatives deterministically without waiting on the 3B LLM.

**Tech Stack:** Python 3, FastAPI, Pydantic, Ollama (`llama3.2:3b`), `pytest`, `unittest.mock`.

**Spec:** [docs/superpowers/specs/2026-12-20-chatbot-response-and-testing-design.md](../specs/2026-12-20-chatbot-response-and-testing-design.md)

## Global Constraints
- Preserve clean plain-text formatting for all user-facing replies: no raw Markdown `**bold**`, `*italic*`, or `#` headers (enforced by `AssistantService._clean_display_reply()`).
- Never use `FTMK` where `FAIX` is intended, except when referring to `Bilik CLeaR FTMK`.
- Do not change the `AssistantQueryResponse` Pydantic schema or Android UI files.
- Act as a warm, welcoming human concierge for new students and visitors (clear orientation, helpful next-step offers like walking directions).
- For unknown rooms/facilities, state clearly that FAIX does not have that room and suggest related FAIX rooms (`"We don't have that room at FAIX..."` + related rooms).
- For unanswerable queries (live/real-time info, private data, or Ollama offline), reply politely with `"Sorry, I'm a guidance robot..."`.

## Review Focus
- **Unknown room with vague or misspelled name** (e.g., `"where is quantum lab"`, `"where is cyber room 99"`): must NOT fall through to a generic greeting or invent a room; must say FAIX doesn't have that room and suggest related FAIX rooms if any match, or offer the 5 blocks / main facilities.
- **General question containing a campus-adjacent word** (e.g., `"explain how a database index works"`, `"write a python function for binary search"`, `"what is artificial intelligence"`): must route to `NLPModule.chat_general()` as a normal LLM question rather than triggering campus lab lookup or recommendation fast-paths.
- **Unanswerable live/private question when Ollama is online vs offline** (e.g., `"what is the stock price of Apple right now"`, `"what is my friend Ali's phone number"`): when online, `GENERAL_CHAT_SYSTEM_PROMPT` guides the LLM to say *"Sorry, I'm a guidance robot..."*; when offline, Step 10 returns *"Sorry, I'm a guidance robot..."* instead of a generic welcome.
- **Multi-turn visitor flow** (`"hi I'm new here"` → `"where is AI Lab 1"` → `"yes"` → `"what about nearest toilet?"`): must maintain warm concierge tone, confirm location first, give step-by-step walking directions on `"yes"`, and resolve nearest toilet from the updated context.
- **Existing regression tests** (`tests/test_all_locations_directions.py`, `tests/test_nearest_toilet.py`, `tests/test_stairs_priority.py`, `tests/test_map_chat_parity.py`): must all continue to pass after edits.

---

### Task 1: Human-Concierge General LLM Prompt & "Guidance Robot" Boundary in `NLPModule`

**Files:**
- Modify: `AI/nlp_module.py:208-214` (`GENERAL_CHAT_SYSTEM_PROMPT`)
- Test: `tests/test_chatbot_full.py`

**Interfaces:**
- Produces: `GENERAL_CHAT_SYSTEM_PROMPT` in `AI/nlp_module.py` instructing Ollama to answer general questions naturally like a standard LLM, act warmly for visitors/students, and reply with `"Sorry, I'm a guidance robot..."` when it genuinely cannot answer (e.g., real-time/live web data, personal/private info, or unknown facts).

- [ ] **Step 1: Write failing test for `GENERAL_CHAT_SYSTEM_PROMPT` rules**

```python
def test_general_chat_prompt_allows_general_qa_and_has_guidance_robot_boundary():
    from AI.nlp_module import GENERAL_CHAT_SYSTEM_PROMPT
    prompt_lower = GENERAL_CHAT_SYSTEM_PROMPT.lower()
    assert "sorry, i'm a guidance robot" in prompt_lower or "sorry, i am a guidance robot" in prompt_lower
    assert "general" in prompt_lower
    assert "visitor" in prompt_lower or "student" in prompt_lower
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_chatbot_full.py::test_general_chat_prompt_allows_general_qa_and_has_guidance_robot_boundary -v`
Expected: FAIL (file or assertion fails because `"sorry, i'm a guidance robot"` is not in `GENERAL_CHAT_SYSTEM_PROMPT`).

- [ ] **Step 3: Update `GENERAL_CHAT_SYSTEM_PROMPT` in `AI/nlp_module.py:208-214`**

Update `GENERAL_CHAT_SYSTEM_PROMPT` so the LLM:
- Acts as a warm, welcoming human-like campus concierge for new students, visitors, and guests at FAIX (UTeM).
- Answers general questions (science, math, coding, writing, study tips, jokes, casual chat) directly and naturally like a normal LLM.
- If a question genuinely cannot be answered (e.g., live/real-time info like today's news/stock prices/live weather, private/personal data, or something it does not know), honestly says: `"Sorry, I'm a guidance robot..."` and offers to help with FAIX campus guidance or other general questions instead of guessing.
- Keeps plain conversational text without `**` or `#` headers.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_chatbot_full.py::test_general_chat_prompt_allows_general_qa_and_has_guidance_robot_boundary -v`
Expected: PASS

---

### Task 2: Unknown Room Suggestions ("We don't have that room at FAIX...") & "Guidance Robot" Offline Fallback in `AssistantService`

**Files:**
- Modify: `module_1_back_end/backend/services/assistant_service.py`
  - Add helper `_suggest_related_rooms(self, query_text: str, limit: int = 3) -> List[Dict[str, Any]]`
  - Update `_check_non_existent_facility()` (lines 1063–1249) for consistent `"We don't have ... at FAIX"` + related rooms wording
  - Update Step 9.5 (lines 3209–3221) so any unmatched location query replies `"We don't have that room at FAIX, but I found rooms that relate to..."` with related FAIX rooms (or Block A–E overview if none match)
  - Update Step 10 (lines 3223–3243) so when Ollama is offline/unavailable or returns empty (and it's not simple math/joke), it replies `"Sorry, I'm a guidance robot..."` with helpful campus guidance examples
- Test: `tests/test_chatbot_full.py`

**Interfaces:**
- Consumes: `self.recommendation_engine.recommend(...)`, `self.repository.search(...)`
- Produces:
  - `AssistantService._suggest_related_rooms(self, query_text: str, limit: int = 3) -> List[Dict[str, Any]]`
  - Updated unknown-room and offline-fallback responses in `AssistantService.handle_query()`.

- [ ] **Step 1: Write failing tests for unknown room suggestions and "guidance robot" offline fallback**

```python
@pytest.mark.asyncio
async def test_unknown_room_suggests_related_faix_rooms():
    service = AssistantService()
    res = await service.handle_query("test_unknown_1", "where is quantum computing lab")
    reply_lower = res["reply"].lower()
    assert "don't have" in reply_lower or "does not exist" in reply_lower
    assert "faix" in reply_lower
    assert res["destination_id"] is None
    # Should suggest related computing/AI/research labs at FAIX
    assert "block" in reply_lower

@pytest.mark.asyncio
async def test_offline_llm_returns_sorry_guidance_robot(monkeypatch):
    service = AssistantService()
    def raise_offline(*args, **kwargs):
        raise RuntimeError("Ollama offline")
    monkeypatch.setattr(service, "get_or_create_session", raise_offline)

    res = await service.handle_query("test_offline_1", "what is the live stock price of Tesla right now?")
    reply_lower = res["reply"].lower()
    assert "sorry" in reply_lower
    assert "guidance robot" in reply_lower
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_chatbot_full.py -k "unknown_room_suggests or offline_llm_returns" -v`
Expected: FAIL

- [ ] **Step 3: Implement `_suggest_related_rooms()` and update Step 9.5 & Step 10 in `assistant_service.py`**

- `_suggest_related_rooms(self, query_text: str, limit: int = 3) -> List[Dict[str, Any]]`:
  Uses `self.recommendation_engine.recommend(query=query_text)` and `self.repository.search(query_text)` to collect up to `limit` unique real FAIX rooms matching keywords in `query_text`.
- In Step 9.5: expand condition so any unmatched location/room inquiry (including `"do you have X"`, `"is there a X"`, `"find X room"`, `"where is X"`) when `loc_match is None` and `not used_general_chat` formats:
  - If related rooms found: `"We don't have '<target>' at FAIX, but I found rooms that relate to your request:\n• ...\n\nWould you like walking directions to one of these?"`
  - If no specific room matches: `"We don't have '<target>' at FAIX. FAIX has 5 connected blocks (Blocks A–E, Levels 1–4) with lecture rooms (BK 1–7, 13–16), AI & Computing Labs, C-ACT, and admin offices. Tell me what you're looking for (like a lab, study spot, or office) and I'll point you the right way!"`
- In Step 10: replace generic greeting fallback with:
  `"Sorry, I'm a guidance robot at FAIX (UTeM), and I can't answer that right now. However, I'd be happy to help you find rooms, labs, offices, food, or give step-by-step walking directions around Blocks A to E! Where would you like to go?"`

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_chatbot_full.py -k "unknown_room_suggests or offline_llm_returns" -v`
Expected: PASS

---

### Task 3: General Question Routing & Human-Concierge Response Polish

**Files:**
- Modify: `module_1_back_end/backend/services/assistant_service.py`
  - Refine `has_campus_rec_context` / `has_campus_reference_intent` / `is_general_ai_query` so general tech/science/coding/study questions (e.g., `"explain what a database is"`, `"write a python function"`, `"what is artificial intelligence"`) are NOT hijacked by campus recommendation or lab lookup fast-paths, and instead flow to `NLPModule.chat_general()`.
  - Polish visitor/new-user greetings, lost-student triage, and location/direction responses in `_handle_conversational_questions()` and `_build_walking_directions_response()` so they sound warm, welcoming, and clear like a human information desk.
- Test: `tests/test_chatbot_full.py`

**Interfaces:**
- Consumes: `NLPModule.chat_general(message)`
- Produces: Clean routing in `AssistantService._handle_query_impl()` distinguishing general LLM questions from campus guidance/recommendation requests.

- [ ] **Step 1: Write failing tests for general question routing (even with tech words like "database" or "ai") and visitor concierge tone**

```python
@pytest.mark.asyncio
async def test_general_tech_question_routes_to_llm_not_campus_rec(monkeypatch):
    service = AssistantService()
    called = {"general": False}

    class FakeNLP:
        def chat_general(self, msg):
            called["general"] = True
            return "A database index is a data structure that speeds up lookups."
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    res = await service.handle_query("test_gen_1", "can you explain what a database index is?")
    assert called["general"] is True
    assert "data structure" in res["reply"].lower()
    assert res["intent"] == "GENERAL_HELP"
    assert res["destination_id"] is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_chatbot_full.py::test_general_tech_question_routes_to_llm_not_campus_rec -v`
Expected: FAIL if `"database"` or `"explain"` triggers campus recommendation/lookup instead of `chat_general`.

- [ ] **Step 3: Refine general vs campus routing and polish concierge responses in `assistant_service.py`**

- Ensure conceptual/general questions (`"explain ..."`, `"what is a ..."`, `"how does ... work"`, `"write a python ..."`, `"tell me a joke"`, `"solve ..."`) without explicit campus room/building/navigation cues (`faix`, `ftmk`, `utem`, `block`, `lab 1`, `bilik`, `makmal`, `where is`, `directions`, `near`, `recommend a place/room/lab`) route to `nlp.chat_general()`.
- Polish `_handle_conversational_questions()` greetings, visitor welcome (`"i'm new here"`, `"first time at faix"`, `"visitor"`), and `_build_walking_directions_response()` so replies feel warm, structured, and human-like, with clean spacing and `•` bullets.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_chatbot_full.py::test_general_tech_question_routes_to_llm_not_campus_rec -v`
Expected: PASS

---

### Task 4: Full End-to-End Chatbot Test Suite & Regression Verification

**Files:**
- Create/Complete: `tests/test_chatbot_full.py`

**Interfaces:**
- Exercises: `AssistantService.handle_query()`, `AssistantService.reset_session()`, FastAPI `POST /api/v1/assistant/query` via `TestClient`, and an optional live Ollama smoke test (auto-skipped if Ollama is not running locally).

- [ ] **Step 1: Expand `tests/test_chatbot_full.py` to test all chatbot capabilities**

Cover all categories:
1. **Guidance & Navigation:**
   - Location query (`"where is AI Lab 1"`) -> returns location info + asks for walking directions, no route yet.
   - Affirmative follow-up (`"yes"`) -> returns step-by-step walking directions + `route_info` + `handoff`.
   - Direct navigation (`"take me to Robotics Lab"`, `"directions from Main Entrance to Seminar Hall"`).
   - Multi-stop (`"bring me to AI Lab 2 but first go to Surau"`).
   - Nearest facility (`"where is the nearest toilet"` from `B_B_L2_AI_LAB_1`).
   - Surrounding / floor / distance / block queries (`"what is near AI Lab 1"`, `"what is on level 2 block b"`, `"how far is C-ACT"`).
   - Recommendations (`"recommend a quiet place to study"`).
2. **Visitor & Human-Concierge Flows:**
   - New visitor / lost student (`"hi I'm new here"`, `"I'm lost"`).
   - Campus amenities (Wi-Fi, printing, parking, food at lobby, surau, vending machines).
3. **Unknown Rooms & Non-Existent Facilities:**
   - Numbered non-existent rooms (`"where is AI Lab 6"`, `"where is BK 9"`).
   - Generic unknown rooms (`"where is quantum computing lab"`, `"do you have a swimming pool"`).
   - Verify `"don't have"` / `"does not exist"` + `"FAIX"` + related room suggestions where applicable.
4. **General Questions & "Guidance Robot" Boundary:**
   - General knowledge, math, coding, jokes routed to `chat_general()`.
   - Unanswerable / offline fallback returning `"Sorry, I'm a guidance robot..."`.
   - Optional live Ollama test (`@pytest.mark.skipif` if Ollama server is unreachable) verifying real `llama3.2:3b` response quality.
5. **Response Formatting Quality:**
   - Every response is non-empty, has no raw `**`, no `# ` markdown headers, no stray `FTMK` (except `Bilik CLeaR FTMK`).
6. **API Endpoint Smoke Test:**
   - `POST /api/v1/assistant/query` and `POST /api/v1/assistant/reset` via FastAPI `TestClient`.

- [ ] **Step 2: Run the full new test suite**

Run: `pytest tests/test_chatbot_full.py -v`
Expected: All tests PASS.

- [ ] **Step 3: Run existing chatbot/navigation regression tests**

Run: `pytest tests/test_all_locations_directions.py tests/test_nearest_toilet.py tests/test_stairs_priority.py tests/test_map_chat_parity.py -v`
Expected: All existing tests PASS.

---

## Self-Review
1. **Spec coverage:** Every item in `2026-12-20-chatbot-response-and-testing-design.md` (general LLM routing, *"Sorry, I'm a guidance robot..."* boundary & offline fallback, *"We don't have that room at FAIX..."* with related suggestions, human-concierge tone for visitors, clean formatting, and full `pytest` suite) is mapped to Tasks 1–4.
2. **Step scan:** Every step specifies exact file paths, method names, and test assertions.
3. **Type consistency:** `_suggest_related_rooms(self, query_text: str, limit: int = 3) -> List[Dict[str, Any]]`, `handle_query`, `chat_general` match across tasks.
4. **Review Focus:** All 5 edge-case classes have dedicated tests in Tasks 1–4.
5. **Proportion:** Concise and focused.
