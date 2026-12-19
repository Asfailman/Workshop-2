# FAIX Chatbot Response Polish & Full Testing Design

**Date:** 2026-12-20  
**Scope:** Small-to-medium enhancement (`AssistantService`, `NLPModule`, and `tests/`)

## Intent & Why
Make the FAIX campus guidance chatbot respond naturally, clearly, and reliably across all query types:
- **Campus guidance** (locations, walking directions, nearest facilities, multi-stop, surrounding rooms) should be accurate and cleanly formatted.
- **General questions** should be answered naturally by the LLM (`Ollama`), just like a standard conversational AI.
- **Unknown rooms/facilities** should clearly say FAIX does not have that room and suggest related rooms that do exist at FAIX.
- **Unanswerable / out-of-capability queries or LLM offline** should politely respond with *"Sorry, I'm a guidance robot..."* instead of falling back to a generic welcome message.
- **Full automated testing** should verify every guidance path, general LLM chat, unknown-room suggestions, fallback behavior, and response formatting.

## Goals & Non-Goals
- **Goals:**
  - Clean, consistent, readable response formatting (clear line breaks, `•` bullets, emojis, no broken Markdown).
  - Unconstrained general Q&A via `NLPModule.chat_general()` when the LLM is online.
  - Honest *"Sorry, I'm a guidance robot..."* fallback when the LLM genuinely cannot answer (e.g., live/real-time info, private data) or when Ollama is offline.
  - *"We don't have that room at FAIX, but I found rooms that relate to..."* with real FAIX alternatives for unknown/non-existent rooms.
  - Comprehensive `pytest` suite covering all chatbot behaviors.
- **Non-Goals:**
  - Changing the Android UI (`MarkdownTextFormatter.kt` / `ChatAdapter.kt`) or API response schema (`AssistantQueryResponse`).
  - Modifying 3D map geometry or robot hardware navigation logic.

## Approaches Considered
1. **Approach A — Backend-first polish in `AssistantService` + `NLPModule` (Selected):**  
   Handle unknown-room matching and related suggestions deterministically using `KnowledgeBaseRepository` + `RecommendationEngine` in `assistant_service.py`, route general questions to `NLPModule.chat_general()`, update `GENERAL_CHAT_SYSTEM_PROMPT` and Step 10 fallback for *"Sorry, I'm a guidance robot..."*, and build a full `pytest` suite.  
   *Trade-off:* Slightly more Python logic in `assistant_service.py`, but fast, deterministic for campus rooms (avoids 3B model hallucinations), and easy to test.
2. **Approach B — Prompt-driven in `NLPModule`:**  
   Rely mainly on `SYSTEM_PROMPT` and `GENERAL_CHAT_SYSTEM_PROMPT` in `AI/nlp_module.py`.  
   *Trade-off:* Less Python code, but slower, inconsistent formatting, and higher risk of the 3B model inventing non-existent rooms.

## Design Summary
1. **General Questions & "Guidance Robot" Boundary (`AI/nlp_module.py`, `assistant_service.py`):**
   - Route non-campus general questions to `NLPModule.chat_general()`.
   - Update `GENERAL_CHAT_SYSTEM_PROMPT` so the LLM answers general knowledge, math, coding, and casual chat naturally, and if it genuinely cannot answer (e.g., real-time/live data, personal/private info, or unknown facts), it replies politely starting with *"Sorry, I'm a guidance robot..."*.
   - Update Step 10 fallback in `assistant_service.py` (when Ollama is offline or returns empty) so non-arithmetic/non-joke queries return a clear *"Sorry, I'm a guidance robot..."* message explaining what it *can* help with at FAIX.
2. **Unknown Rooms & Related Suggestions (`assistant_service.py`):**
   - Update `_check_non_existent_facility()` and Step 9.5 so unknown rooms reply with *"We don't have that room at FAIX, but I found rooms that relate to..."* and list up to 3–4 relevant FAIX rooms from `RecommendationEngine` / `KnowledgeBaseRepository`.
3. **Response Formatting (`assistant_service.py`):**
   - Keep clean, scannable plain-text formatting (consistent spacing, `•` bullets, emojis, no raw `**` or `#` artifacts via `_clean_display_reply()`), and remove any stale `FTMK` references where `FAIX` is intended (preserving `Bilik CLeaR FTMK`).
4. **Full Testing (`tests/test_chatbot_full.py`):**
   - Cover: greetings/identity, location queries + confirmation follow-up, walking directions (default origin, explicit `from A to B`, multi-stop, stairs priority), nearest toilet/surrounding/block/floor/distance queries, recommendations, unknown/non-existent rooms with related suggestions, general LLM questions (mocked + optional live Ollama check), "sorry I'm a guidance robot" fallbacks, and clean formatting assertions.

## Left to Implementation
- Exact wording of templates and keyword heuristics for related-room fallback matching.
- Running the full `pytest` suite (and live Ollama check if Ollama is running locally) to verify all cases pass.
