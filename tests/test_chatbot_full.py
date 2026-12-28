import asyncio
import os
import re
import sys
import urllib.request

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "module_1_back_end")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend.services.assistant_service import AssistantService


def _is_ollama_reachable() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def _assert_clean_formatting(reply: str) -> None:
    assert reply and reply.strip(), "Reply must be non-empty"
    assert "**" not in reply, f"Raw '**' found in reply: {reply!r}"
    assert not re.search(r"\*[^*\n]+\*", reply), f"Italic '*...*' leak found in reply: {reply!r}"
    assert not re.search(r"(?m)^#+\s", reply), f"Markdown header '# ' found in reply: {reply!r}"
    cleaned = re.sub(r"Bilik CLeaR FTMK", "", reply, flags=re.IGNORECASE)
    assert "ftmk" not in cleaned.lower(), f"Stray 'FTMK' found in reply: {reply!r}"


class _FakeGeneralNLP:
    def __init__(self, reply_fn=None):
        self.calls = []
        self._reply_fn = reply_fn or (lambda msg: f"General answer for: {msg}")

    def chat_general(self, msg: str) -> str:
        self.calls.append(msg)
        return self._reply_fn(msg)

    def record_turn(self, *args, **kwargs) -> None:
        pass


def test_general_chat_prompt_allows_general_qa_and_has_guidance_robot_boundary():
    from AI.nlp_module import GENERAL_CHAT_SYSTEM_PROMPT
    prompt_lower = GENERAL_CHAT_SYSTEM_PROMPT.lower()
    assert "sorry, i'm a guidance robot" in prompt_lower or "sorry, i am a guidance robot" in prompt_lower
    assert "general" in prompt_lower
    assert "visitor" in prompt_lower or "student" in prompt_lower


def test_unknown_room_suggests_related_faix_rooms():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_unknown_1", "where is quantum computing lab"))
    reply_lower = res["reply"].lower()
    assert "don't have" in reply_lower or "does not exist" in reply_lower or "does not have" in reply_lower
    assert "faix" in reply_lower
    assert res["destination_id"] is None
    # Should suggest related computing/AI/research labs at FAIX
    assert "block" in reply_lower


def test_offline_llm_returns_sorry_guidance_robot(monkeypatch):
    service = AssistantService()
    def raise_offline(*args, **kwargs):
        raise RuntimeError("Ollama offline")
    monkeypatch.setattr(service, "get_or_create_session", raise_offline)

    res = asyncio.run(service.handle_query("test_offline_1", "what is the live stock price of Tesla right now?"))
    reply_lower = res["reply"].lower()
    assert "sorry" in reply_lower
    assert "guidance robot" in reply_lower


def test_empty_chat_general_returns_sorry_guidance_robot(monkeypatch):
    service = AssistantService()

    class EmptyNLP:
        def chat_general(self, msg):
            return "   "

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: EmptyNLP())
    res = asyncio.run(service.handle_query("test_empty_gen_1", "hello there friend"))
    reply_lower = res["reply"].lower()
    assert "sorry" in reply_lower
    assert "guidance robot" in reply_lower


def test_offline_general_tell_me_about_returns_guidance_robot(monkeypatch):
    service = AssistantService()
    monkeypatch.setattr(service, "get_or_create_session", lambda sid: (_ for _ in ()).throw(RuntimeError("Ollama offline")))

    res = asyncio.run(service.handle_query("test_tell_me_1", "tell me about python"))
    reply_lower = res["reply"].lower()
    assert "sorry" in reply_lower
    assert "guidance robot" in reply_lower
    assert "don't have 'python'" not in reply_lower


def test_offline_short_where_never_returns_none(monkeypatch):
    service = AssistantService()
    monkeypatch.setattr(service, "get_or_create_session", lambda sid: (_ for _ in ()).throw(RuntimeError("Ollama offline")))

    res = asyncio.run(service.handle_query("test_short_where_1", "where?"))
    assert res["reply"] is not None
    reply_lower = res["reply"].lower()
    assert "sorry" in reply_lower
    assert "guidance robot" in reply_lower


def test_general_tech_question_routes_to_llm_not_campus_rec(monkeypatch):
    service = AssistantService()
    called = {"general": False}

    class FakeNLP:
        def chat_general(self, msg):
            called["general"] = True
            return "A database index is a data structure that speeds up lookups."
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    res = asyncio.run(service.handle_query("test_gen_1", "can you explain what a database index is?"))
    assert called["general"] is True
    assert "data structure" in res["reply"].lower()
    assert res["intent"] == "GENERAL_HELP"
    assert res["destination_id"] is None


def test_new_visitor_greeting_gets_warm_concierge_welcome():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_visitor_1", "hi I'm new here, first time visiting FAIX"))
    reply_lower = res["reply"].lower()
    assert "welcome" in reply_lower
    assert "faix" in reply_lower
    assert "block" in reply_lower or "directions" in reply_lower


def test_general_tech_recommendation_and_ai_concept_route_to_llm(monkeypatch):
    service = AssistantService()
    calls = []

    class FakeNLP:
        def chat_general(self, msg):
            calls.append(msg)
            return f"General answer for: {msg}"
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    res1 = asyncio.run(service.handle_query("test_gen_rec_1", "recommend a good database for my project"))
    assert res1["intent"] == "GENERAL_HELP"
    assert res1["destination_id"] is None
    assert "general answer" in res1["reply"].lower()

    res2 = asyncio.run(service.handle_query("test_gen_ai_1", "what is artificial intelligence?"))
    assert res2["intent"] == "GENERAL_HELP"
    assert res2["destination_id"] is None
    assert "general answer" in res2["reply"].lower()
    assert len(calls) == 2


def test_lost_student_reply_has_no_raw_markdown_asterisks():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_lost_1", "i am lost, where am i?"))
    assert "*" not in res["reply"]
    assert "block" in res["reply"].lower()


def test_campus_what_is_good_place_to_study_routes_to_campus_not_general_chat(monkeypatch):
    service = AssistantService()
    called = {"general": False}

    class FakeNLP:
        def chat_general(self, msg):
            called["general"] = True
            return "You can study anywhere."
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    res = asyncio.run(service.handle_query("test_campus_study_1", "what is a good place to study?"))
    assert called["general"] is False
    assert res["intent"] == "FACILITY_INFO"
    assert "c-act" in res["reply"].lower()


def test_general_learning_and_sql_queries_route_to_chat_general(monkeypatch):
    service = AssistantService()
    calls = []

    class FakeNLP:
        def chat_general(self, msg):
            calls.append(msg)
            return f"General answer for: {msg}"
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    for idx, q in enumerate([
        "where can i learn python?",
        "how do i study effectively?",
        "write a SQL query",
        "how do i print in python?",
        "what is 3d printing?",
        "what do pandas eat?",
    ]):
        res = asyncio.run(service.handle_query(f"test_gen_learn_{idx}", q))
        assert res["intent"] == "GENERAL_HELP"
        assert res["destination_id"] is None
        assert "general answer" in res["reply"].lower()

    assert len(calls) == 6


def test_campus_what_is_best_place_to_eat_routes_to_food_guidance(monkeypatch):
    service = AssistantService()
    called = {"general": False}

    class FakeNLP:
        def chat_general(self, msg):
            called["general"] = True
            return "Try a restaurant."
        def record_turn(self, *args, **kwargs):
            pass

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: FakeNLP())

    res = asyncio.run(service.handle_query("test_campus_eat_1", "what is the best place to eat?"))
    assert called["general"] is False
    assert res["intent"] == "FACILITY_INFO"
    assert "main entrance" in res["reply"].lower() or "lobby" in res["reply"].lower()


# =====================================================================
# 1. Guidance & Navigation
# =====================================================================

def test_location_query_then_affirmative_followup_gives_directions():
    service = AssistantService()
    sid = "test_nav_followup_1"

    res1 = asyncio.run(service.handle_query(sid, "where is AI Lab 1"))
    assert res1["destination_id"] == "B_B_L2_AI_LAB_1"
    assert res1["route_info"] is None
    reply1_lower = res1["reply"].lower()
    assert "block b" in reply1_lower
    assert "direction" in reply1_lower or "guide" in reply1_lower or "walk" in reply1_lower

    res2 = asyncio.run(service.handle_query(sid, "yes", current_location_id="MAIN_ENTRANCE"))
    assert res2["destination_id"] == "B_B_L2_AI_LAB_1"
    assert res2["route_info"] is not None
    assert res2["handoff"] is not None
    assert len(res2["route_info"].get("steps", [])) > 0


def test_direct_navigation_and_explicit_origin_directions():
    service = AssistantService()

    res1 = asyncio.run(
        service.handle_query("test_nav_direct_1", "take me to Robotics Lab", current_location_id="MAIN_ENTRANCE")
    )
    assert res1["intent"] == "GUIDANCE_REQUEST"
    assert res1["destination_id"] is not None
    assert "robotics" in res1["destination_id"].lower() or "robotics" in res1["reply"].lower()
    assert res1["route_info"] is not None

    res2 = asyncio.run(
        service.handle_query("test_nav_direct_2", "directions from Main Entrance to Seminar Hall")
    )
    assert res2["intent"] == "GUIDANCE_REQUEST"
    assert res2["destination_id"] is not None
    assert res2["route_info"] is not None


def test_multi_stop_navigation():
    service = AssistantService()
    res = asyncio.run(
        service.handle_query(
            "test_nav_multistop_1",
            "bring me to AI Lab 2 but first go to Surau",
            current_location_id="MAIN_ENTRANCE",
        )
    )
    assert res["intent"] == "GUIDANCE_REQUEST"
    assert res["route_info"] is not None
    reply_lower = res["reply"].lower()
    assert "surau" in reply_lower
    assert "ai lab 2" in reply_lower


def test_nearest_facility_from_ai_lab_1():
    service = AssistantService()
    res = asyncio.run(
        service.handle_query(
            "test_nav_nearest_1",
            "where is the nearest toilet",
            current_location_id="B_B_L2_AI_LAB_1",
        )
    )
    assert res["destination_id"] is not None
    assert "toilet" in res["reply"].lower() or "restroom" in res["reply"].lower()


def test_surrounding_floor_distance_and_block_queries():
    service = AssistantService()

    res_near = asyncio.run(service.handle_query("test_nav_near_1", "what is near AI Lab 1"))
    assert "block" in res_near["reply"].lower() or "ai lab" in res_near["reply"].lower()

    res_floor = asyncio.run(service.handle_query("test_nav_floor_1", "what is on level 2 block b"))
    assert "level 2" in res_floor["reply"].lower() or "ai lab" in res_floor["reply"].lower()

    res_dist = asyncio.run(
        service.handle_query(
            "test_nav_dist_1",
            "how far is C-ACT",
            current_location_id="MAIN_ENTRANCE",
        )
    )
    reply_dist = res_dist["reply"].lower()
    assert res_dist["destination_id"] == "B_A_L1_C_ACT"
    assert re.search(r"\b\d+(?:\.\d+)?\s*(?:m|meters?|min|minutes?)\b", reply_dist)

    res_block = asyncio.run(service.handle_query("test_nav_block_1", "which block is AI Lab 1 in"))
    assert "block b" in res_block["reply"].lower()


def test_recommendation_quiet_place_to_study():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_nav_rec_1", "recommend a quiet place to study"))
    assert res["intent"] in ("RECOMMENDATION", "FACILITY_INFO", "LOCATION_QUERY")
    assert res["reply"].strip()
    assert "c-act" in res["reply"].lower() or "study" in res["reply"].lower() or "block" in res["reply"].lower()


# =====================================================================
# 2. Visitor & Human-Concierge Flows
# =====================================================================

def test_lost_student_receives_concierge_orientation():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_visitor_lost_1", "I'm lost"))
    reply_lower = res["reply"].lower()
    assert "block" in reply_lower
    assert "help" in reply_lower or "where" in reply_lower or "entrance" in reply_lower


@pytest.mark.parametrize("query,expected_keywords", [
    ("is there wifi here?", ["eduroam", "utem-guest", "wifi", "wi-fi"]),
    ("where can I print my assignment at campus?", ["c-act", "printing", "photostat", "print"]),
    ("where is the parking area?", ["parking", "car park", "bays"]),
    ("is there food at the lobby?", ["nasi lemak", "lobby", "vendors", "food"]),
    ("where is the surau?", ["surau", "prayer"]),
    ("are there any vending machines?", ["vending", "drinks", "snack"]),
])
def test_campus_amenities_guidance(query, expected_keywords):
    service = AssistantService()
    res = asyncio.run(service.handle_query(f"test_amenity_{hash(query)}", query))
    reply_lower = res["reply"].lower()
    assert any(kw in reply_lower for kw in expected_keywords), f"Unexpected reply for {query!r}: {res['reply']!r}"


# =====================================================================
# 3. Unknown Rooms & Non-Existent Facilities
# =====================================================================

@pytest.mark.parametrize("query", [
    "where is AI Lab 6",
    "where is BK 9",
    "do you have a swimming pool",
    "is there a rooftop garden",
])
def test_nonexistent_and_unknown_rooms_return_clear_negative(query):
    service = AssistantService()
    res = asyncio.run(service.handle_query(f"test_unknown_{hash(query)}", query))
    reply_lower = res["reply"].lower()
    assert "don't have" in reply_lower or "does not exist" in reply_lower or "does not have" in reply_lower
    assert "faix" in reply_lower
    assert res["destination_id"] is None


def test_rooftop_cafe_routes_to_food_amenity_no_cafeteria_guidance():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_unknown_rooftop_cafe", "is there a rooftop cafe"))
    reply_lower = res["reply"].lower()
    assert "does not have" in reply_lower
    assert "faix" in reply_lower
    assert res["destination_id"] == "MAIN_ENTRANCE"


def test_step9_5_no_match_fallback_returns_block_a_to_e_overview():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_unknown_xyz", "where is xyzzyx99 room"))
    reply_lower = res["reply"].lower()
    assert "don't have" in reply_lower or "does not exist" in reply_lower or "does not have" in reply_lower
    assert "faix" in reply_lower
    assert "block" in reply_lower
    assert res["destination_id"] is None


# =====================================================================
# 4. General Questions & "Guidance Robot" Boundary
# =====================================================================

@pytest.mark.parametrize("query", [
    "what is the capital of Japan?",
    "what is 125 * 8?",
    "write a python function to reverse a string",
    "tell me a joke",
])
def test_general_knowledge_math_coding_jokes_route_to_chat_general(monkeypatch, query):
    service = AssistantService()
    fake_nlp = _FakeGeneralNLP()
    monkeypatch.setattr(service, "get_or_create_session", lambda sid: fake_nlp)

    res = asyncio.run(service.handle_query(f"test_gen_q_{hash(query)}", query))
    assert len(fake_nlp.calls) == 1
    assert res["intent"] == "GENERAL_HELP"
    assert res["destination_id"] is None
    assert "general answer" in res["reply"].lower()


@pytest.mark.skipif(
    not _is_ollama_reachable(),
    reason="Live Ollama server at http://localhost:11434 is unreachable",
)
def test_live_ollama_general_question_smoke():
    service = AssistantService()
    res = asyncio.run(service.handle_query("test_live_ollama_1", "what is machine learning in one sentence?"))
    assert res["intent"] == "GENERAL_HELP"
    assert res["destination_id"] is None
    _assert_clean_formatting(res["reply"])
    assert len(res["reply"].strip()) > 10


# =====================================================================
# 5. Response Formatting Quality
# =====================================================================

def test_broad_sample_response_formatting_quality(monkeypatch):
    service = AssistantService()
    fake_nlp = _FakeGeneralNLP(lambda msg: "Python is a high-level programming language.")

    campus_queries = [
        ("where is AI Lab 1", ""),
        ("take me to Robotics Lab", "MAIN_ENTRANCE"),
        ("where is the nearest toilet", "B_B_L2_AI_LAB_1"),
        ("what is near AI Lab 1", ""),
        ("hi I'm new here, first time visiting FAIX", ""),
        ("I'm lost", ""),
        ("where is the surau?", ""),
        ("where is AI Lab 6", ""),
        ("where is xyzzyx99 room", ""),
        ("recommend a quiet place to study", ""),
    ]

    for idx, (q, loc) in enumerate(campus_queries):
        res = asyncio.run(service.handle_query(f"test_fmt_campus_{idx}", q, current_location_id=loc))
        _assert_clean_formatting(res["reply"])

    monkeypatch.setattr(service, "get_or_create_session", lambda sid: fake_nlp)
    res_gen = asyncio.run(service.handle_query("test_fmt_gen_1", "what is Python?"))
    _assert_clean_formatting(res_gen["reply"])


# =====================================================================
# 6. API Endpoint Smoke Test
# =====================================================================

def test_fastapi_assistant_query_and_reset_endpoints():
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)

    q_resp = client.post(
        "/api/v1/assistant/query",
        json={
            "message": "where is AI Lab 1",
            "session_id": "test_api_session_1",
            "current_location_id": "MAIN_ENTRANCE",
        },
    )
    assert q_resp.status_code == 200
    data = q_resp.json()
    assert data["destination_id"] == "B_B_L2_AI_LAB_1"
    assert data["session_id"] == "test_api_session_1"
    _assert_clean_formatting(data["reply"])

    r_resp = client.post(
        "/api/v1/assistant/reset",
        json={"session_id": "test_api_session_1"},
    )
    assert r_resp.status_code == 200
    reset_data = r_resp.json()
    assert reset_data["status"] == "ok"
    assert reset_data["session_id"] == "test_api_session_1"


# =====================================================================
# 7. Bug-Fix Regressions (Origin/Dest Extraction & Ollama Timeout/Math)
# =====================================================================

def test_want_to_go_meet_room_but_right_now_at_ai_lab_4():
    service = AssistantService()
    res = asyncio.run(
        service.handle_query(
            "test_bug_meet_room_1",
            "can I know I want to go meet room but Right now I'm at ai lab 4",
        )
    )
    assert res["intent"] == "GUIDANCE_REQUEST"
    assert res["destination_id"] == "B_A_L4_MAIN_MEETING_ROOM"
    assert res["handoff"] is not None
    assert res["handoff"]["start_id"] == "B_B_L2_AI_LAB_4"
    assert res["handoff"]["destination_id"] == "B_A_L4_MAIN_MEETING_ROOM"


def test_colloquial_math_fallback_when_ollama_unavailable(monkeypatch):
    service = AssistantService()
    monkeypatch.setattr(service, "get_or_create_session", lambda sid: (_ for _ in ()).throw(TimeoutError("timed out")))
    res = asyncio.run(service.handle_query("test_bug_math_1", "what it's 2+2"))
    assert "4" in res["reply"]
    assert "guidance robot" not in res["reply"].lower()


def test_nlp_module_default_timeout_allows_local_inference():
    import inspect
    from AI.nlp_module import NLPModule
    sig = inspect.signature(NLPModule.__init__)
    assert sig.parameters["timeout"].default >= 45.0


