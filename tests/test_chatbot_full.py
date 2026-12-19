import asyncio
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "module_1_back_end")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend.services.assistant_service import AssistantService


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
    assert "don't have" in reply_lower or "does not exist" in reply_lower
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
