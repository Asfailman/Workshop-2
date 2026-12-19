import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


def test_general_chat_prompt_allows_general_qa_and_has_guidance_robot_boundary():
    from AI.nlp_module import GENERAL_CHAT_SYSTEM_PROMPT
    prompt_lower = GENERAL_CHAT_SYSTEM_PROMPT.lower()
    assert "sorry, i'm a guidance robot" in prompt_lower or "sorry, i am a guidance robot" in prompt_lower
    assert "general" in prompt_lower
    assert "visitor" in prompt_lower or "student" in prompt_lower
